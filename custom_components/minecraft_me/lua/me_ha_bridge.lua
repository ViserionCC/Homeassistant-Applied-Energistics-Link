--[[
  ME Bridge + Draconic Energy Core -> Home Assistant (Integration "Minecraft ME")
  Version : 2.2
  Benoetigt: CC:Tweaked + Advanced Peripherals (ME Bridge) + AE2
             in HA: Integration custom_components/minecraft_me

  Schickt alle 30 Sekunden ein einziges Datenpaket an den Webhook der
  Integration. Ranglisten, Favoriten, Icons und die Item-Sensoren macht
  Home Assistant selbst. Kein Token mehr noetig.

  Ab 2.1 holt es ausserdem Autocrafting-Auftraege aus Home Assistant ab
  (alle craftPoll Sekunden) und startet sie im ME-System.
  Ab 2.2 meldet es alle laufenden Crafting-Auftraege des ME-Systems.

  Den Energy Core liest es direkt (Pylon per Wired Modem) oder empfaengt
  ihn per Ender Modem vom Computer am Pylon (draconic_core_sender).

  Als "startup.lua" speichern.  [U] = sofort senden  [Strg+T] = beenden
]]

local CONFIG = {
  -- Adresse deines Home Assistant, ohne "/" am Ende
  haUrl     = "http://homeassistant.local:8123",
  -- muss mit der Webhook-ID der Integration uebereinstimmen
  -- (wird beim Hinzufuegen der Integration in HA angezeigt)
  webhookId = "HIER_WEBHOOK_ID_EINTRAGEN",

  interval  = 30,     -- Sekunden zwischen den Sendungen
  fluids    = true,
  craftPoll = 5,      -- Sekunden zwischen Craft-Abfragen (0 = kein Autocrafting)

  core         = true,
  coreProtocol = "draconic_core",
  coreTimeout  = 120,
}

-- ------------------------------------------------------------------

local VERSION = "2.2"
local EMPTY   = textutils.empty_json_array or {}
local HEADERS = { ["Content-Type"] = "application/json" }

local coreMsg, coreMsgTime, coreFrom = nil, 0, nil
local corePrev = nil
local craftResults = {}       -- Ergebnisse, die mit dem naechsten Paket an HA gehen

-- ---------- Hilfsfunktionen ----------

local function num(v) return tonumber(v) or 0 end

local function fmt(n)
  local s = string.format("%.0f", num(n))
  local r = s:reverse():gsub("(%d%d%d)", "%1."):reverse()
  return (r:gsub("^%.", ""))
end

local function short(n)
  n = num(n)
  local units = { "", " K", " M", " G", " T", " P", " E" }
  local i, a = 1, math.abs(n)
  while a >= 1000 and i < #units do a, i = a / 1000, i + 1 end
  local s = string.format(i == 1 and "%.0f" or "%.2f", a):gsub("%.", ",")
  return (n < 0 and "-" or "") .. s .. units[i]
end

local function prettyId(id)
  local r = tostring(id):gsub("^.-:", ""):gsub("_", " "):gsub("^%l", string.upper)
  return r
end

local function cleanName(s, id)
  if type(s) ~= "string" or s == "" then return prettyId(id) end
  s = s:gsub("\194\167.", ""):gsub("\167.", "")
  s = s:match("^%[(.*)%]$") or s
  return s
end

local function handleRednet(sender, msg, proto)
  if proto == CONFIG.coreProtocol and type(msg) == "table" then
    coreMsg, coreMsgTime, coreFrom = msg, os.epoch("utc"), sender
  end
end

-- ---------- Peripherie ----------

local function call(dev, names, ...)
  local lastErr = "Methode nicht vorhanden"
  for _, n in ipairs(names) do
    if type(dev[n]) == "function" then
      local ok, res, msg = pcall(dev[n], ...)
      if ok and res ~= nil then return res end
      lastErr = ok and tostring(msg) or tostring(res)
    end
  end
  return nil, lastErr
end

local function findBridge()
  return peripheral.find("me_bridge") or peripheral.find("meBridge")
end

local function findCore()
  for _, name in ipairs(peripheral.getNames()) do
    local t = peripheral.getType(name)
    if t ~= "me_bridge" and t ~= "meBridge" then
      local p = peripheral.wrap(name)
      if p and type(p.getEnergyStored) == "function" and type(p.getMaxEnergyStored) == "function" then
        return p
      end
    end
  end
  return nil
end

local function getAllItems(bridge)
  local names = { "getItems", "listItems" }
  local okM, methods = pcall(peripheral.getMethods, peripheral.getName(bridge))
  if not okM or type(methods) ~= "table" then methods = {} end
  for _, m in ipairs(methods) do
    local l = m:lower()
    if (l:find("^get.*items$") or l:find("^list.*items$")) and not l:find("craft")
       and m ~= "getItems" and m ~= "listItems" then
      names[#names + 1] = m
    end
  end
  local raw, err = call(bridge, names, {})
  if type(raw) == "table" then return raw end
  local raw2, err2 = call(bridge, names)
  if type(raw2) == "table" then return raw2 end
  return nil, err .. " / " .. err2
end

-- Gleiche ID + Name zusammenfassen, kompakt fuer den Versand
local function collect(raw, isFluid)
  local map, list, total = {}, {}, 0
  for _, it in pairs(type(raw) == "table" and raw or {}) do
    if type(it) == "table" and type(it.name) == "string" then
      local amount = num(it.amount or it.count)
      local name   = cleanName(it.displayName, it.name)
      local key    = it.name .. "|" .. name
      local e = map[key]
      if not e then
        e = { n = name, id = it.name, a = 0 }
        map[key] = e
        list[#list + 1] = e
      end
      e.a = e.a + amount
      if not isFluid and it.isCraftable then e.c = true end
      total = total + amount
    end
  end
  return list, total
end

local function coreData()
  local p = findCore()
  if p then
    local d = {
      s = num(call(p, { "getEnergyStored" })),
      m = num(call(p, { "getMaxEnergyStored" })),
      t = tonumber((call(p, { "getTransferPerTick" }))),
      time = os.epoch("utc"),
    }
    if d.t == nil and corePrev and d.time > corePrev.time then
      d.t = (d.s - corePrev.s) / ((d.time - corePrev.time) / 50)
    end
    corePrev = d
    return { s = d.s, m = d.m, t = d.t, q = "lokal (" .. peripheral.getName(p) .. ")" }
  end
  if coreMsg and (os.epoch("utc") - coreMsgTime) <= CONFIG.coreTimeout * 1000 then
    return { s = num(coreMsg.stored), m = num(coreMsg.max), t = tonumber(coreMsg.transfer),
             q = "Ender Modem von #" .. tostring(coreFrom) }
  end
  return nil
end

-- ---------- Autocrafting ----------

local function getCraftables(bridge)
  local raw = call(bridge, { "getCraftableItems", "listCraftableItems" }, {})
  if type(raw) ~= "table" then raw = call(bridge, { "getCraftableItems", "listCraftableItems" }) end
  local list, seen = {}, {}
  for _, it in pairs(type(raw) == "table" and raw or {}) do
    if type(it) == "table" and type(it.name) == "string" and not seen[it.name] then
      seen[it.name] = true
      list[#list + 1] = { id = it.name, n = cleanName(it.displayName, it.name) }
    end
  end
  return list
end

-- Laufende Crafting-Auftraege im ME-System (Feldnamen je nach AP-Version verschieden)
local function jobEntry(job, cpuName)
  if type(job) ~= "table" then return nil end
  local res = job.resource or job.storage or job.item or job.output or job
  if type(res) ~= "table" or type(res.name) ~= "string" then return nil end
  local total = num(job.quantity or job.amount or job.count or res.count or res.amount)
  local p = tonumber(job.completion or job.progress)
  if p == nil and tonumber(job.crafted) and total > 0 then p = num(job.crafted) / total end
  if p and p > 1 then p = p / 100 end
  return { id = res.name, n = cleanName(res.displayName, res.name), a = total, p = p,
           cpu = cpuName or (type(job.cpu) == "table" and job.cpu.name) or nil }
end

local function getActiveJobs(bridge)
  local list = {}
  local tasks = call(bridge, { "getCraftingTasks", "listCraftingTasks" })
  if type(tasks) == "table" then
    for _, t in pairs(tasks) do
      local e = jobEntry(t)
      if e then list[#list + 1] = e end
    end
    return list
  end
  local cpus = call(bridge, { "getCraftingCPUs", "listCraftingCPUs" })
  for i, cpu in pairs(type(cpus) == "table" and cpus or {}) do
    if type(cpu) == "table" and cpu.isBusy then
      local name = (type(cpu.name) == "string" and cpu.name ~= "") and cpu.name or ("CPU " .. tostring(i))
      local e = jobEntry(cpu.craftingJob, name)
      if e then list[#list + 1] = e
      else list[#list + 1] = { id = "?", n = "(unbekannt)", a = 0, cpu = name } end
    end
  end
  return list
end

local function craftOne(bridge, job)
  if type(bridge.craftItem) ~= "function" then
    return false, "ME Bridge kann nicht craften"
  end
  local ok, res, err = pcall(bridge.craftItem, { name = job.id, count = math.floor(tonumber(job.n) or 1) })
  if not ok then return false, tostring(res) end
  if res == true or type(res) == "table" then return true end
  return false, tostring(err or "Nicht craftbar oder Zutaten fehlen")
end

local function handleJobs(st, jobs)
  if type(jobs) ~= "table" or #jobs == 0 then return end
  local bridge = findBridge()
  for _, job in ipairs(jobs) do
    local ok, err
    if bridge then ok, err = craftOne(bridge, job) else ok, err = false, "Kein ME Bridge gefunden" end
    craftResults[#craftResults + 1] = { j = job.j, ok = ok, e = err }
    st.craft = (ok and "gestartet: " or "Fehler: ") .. tostring(job.n) .. "x " .. tostring(job.id)
  end
end

-- Antwort von HA lesen; true, wenn der Webhook sie angenommen hat
local function readAnswer(st, res)
  local text = res.readAll() or ""
  res.close()
  local ans = textutils.unserializeJSON(text)
  if type(ans) ~= "table" or ans.ok ~= true then return false end
  craftResults = {}
  handleJobs(st, ans.craft)
  return true
end

local function poll(st)
  local msg = {
    v = VERSION, computer = os.getComputerID(), poll = true,
    craft = (#craftResults > 0) and craftResults or EMPTY,
  }
  local bridge = findBridge()
  if bridge then
    local jobs = getActiveJobs(bridge)
    msg.jobs = (#jobs > 0) and jobs or EMPTY
  end
  local body = textutils.serializeJSON(msg)
  local res = http.post(CONFIG.haUrl .. "/api/webhook/" .. CONFIG.webhookId, body, HEADERS)
  if res then readAnswer(st, res) end
end

-- ---------- Anzeige ----------

local function col(c) return term.isColor() and c or colors.white end

local function draw(st)
  local w = term.getSize()
  term.setBackgroundColor(colors.black)
  term.clear()
  term.setCursorPos(1, 1)
  term.setBackgroundColor(term.isColor() and colors.blue or colors.gray)
  term.setTextColor(colors.white)
  term.clearLine()
  term.write(" ME -> Home Assistant  v" .. VERSION)
  term.setBackgroundColor(colors.black)

  local function row(y, label, value, c)
    term.setCursorPos(2, y)
    term.setTextColor(colors.lightGray)
    term.write(label)
    term.setCursorPos(17, y)
    term.setTextColor(c or colors.white)
    term.write(tostring(value):sub(1, math.max(1, w - 17)))
  end

  local sc = st.ok == true and colors.lime or (st.ok == false and colors.red or colors.yellow)
  row(3,  "Status",       st.msg, col(sc))
  row(4,  "Letztes OK",   st.lastOk or "-")
  row(5,  "Item-Typen",   fmt(st.items))
  row(6,  "Items gesamt", fmt(st.total))
  row(7,  "Datenpaket",   ("%.1f KB"):format(st.bytes / 1024))
  row(8,  "Durchlauf",    st.runs)
  row(9,  "Bridge",       st.diag or "-")
  if CONFIG.core then
    row(10, "Energy Core", st.core or "keine Daten", st.coreOk and col(colors.lime) or col(colors.orange))
    row(11, "Ender Modem", st.modem or "keins gefunden")
  end
  if CONFIG.craftPoll > 0 then
    row(12, "Crafting", st.craft or "bereit")
  end

  term.setCursorPos(2, 14)
  term.setTextColor(colors.gray)
  term.write("[U] Senden   [Strg+T] Beenden")

  if st.ok == false then
    term.setCursorPos(1, 16)
    term.setTextColor(col(colors.red))
    print(st.msg)
  end
  term.setTextColor(colors.white)
end

-- ---------- Ein Durchlauf ----------

local function update(st)
  local payload = { v = VERSION, computer = os.getComputerID() }

  -- Energy Core
  if CONFIG.core then
    local c = coreData()
    if c then
      payload.core = c
      local pct = c.m > 0 and (c.s / c.m * 100) or 0
      st.core, st.coreOk = short(c.s) .. "RF  (" .. string.format("%.4f", pct) .. " %)", true
    else
      st.core, st.coreOk = "keine Daten", false
    end
  end

  -- ME Bridge
  local bridge, why = findBridge(), nil
  if not bridge then
    why = "Kein ME Bridge gefunden"
    payload.me = { status = "Bridge fehlt", grund = why }
  else
    local connected = call(bridge, { "isConnected" })
    local online    = call(bridge, { "isOnline" })
    st.diag = "verbunden=" .. tostring(connected) .. "  online=" .. tostring(online)
    local raw, err = getAllItems(bridge)
    local hasItems = type(raw) == "table" and next(raw) ~= nil
    if not hasItems and (connected == false or online == false or type(raw) ~= "table") then
      if connected == false then why = "Bridge nicht mit dem ME-Netz verbunden"
      elseif online == false then why = "ME-Grid offline (kein Strom oder kein Kanal)"
      else why = "Item-Abfrage fehlgeschlagen: " .. tostring(err) end
      payload.me = { status = "ME offline", grund = why }
    else
      local items, total = collect(raw, false)
      st.items, st.total = #items, total
      payload.items = (#items > 0) and items or EMPTY
      if CONFIG.craftPoll > 0 then
        local cr = getCraftables(bridge)
        payload.cr = (#cr > 0) and cr or EMPTY
      end
      local jobs = getActiveJobs(bridge)
      payload.jobs = (#jobs > 0) and jobs or EMPTY
      if CONFIG.fluids then
        local fl = collect(call(bridge, { "getFluids", "listFluids", "listFluid" }, {}), true)
        payload.fluids = (#fl > 0) and fl or EMPTY
      end
      payload.me = {
        status          = "online",
        speicher_belegt = num(call(bridge, { "getUsedItemStorage" })),
        speicher_gesamt = num(call(bridge, { "getTotalItemStorage" })),
        energie         = num(call(bridge, { "getStoredEnergy", "getEnergyStorage" })),
        energie_max     = num(call(bridge, { "getEnergyCapacity", "getMaxEnergyStorage" })),
        verbrauch       = num(call(bridge, { "getEnergyUsage" })),
      }
    end
  end

  -- Senden (ein einziges Paket)
  if #craftResults > 0 then payload.craft = craftResults end
  local body = textutils.serializeJSON(payload)
  st.bytes = #body
  st.ok, st.msg = nil, "Sende ..."
  draw(st)
  local res, err, errRes = http.post(CONFIG.haUrl .. "/api/webhook/" .. CONFIG.webhookId, body, HEADERS)
  if not res then
    local code = errRes and errRes.getResponseCode() or nil
    if errRes then errRes.close() end
    st.ok, st.msg = false, "Home Assistant: " .. (code and ("HTTP " .. code) or tostring(err))
    return
  end
  if not readAnswer(st, res) then
    st.ok, st.msg = false, "Webhook unbekannt: Integration in HA eingerichtet? Webhook-ID gleich?"
    return
  end

  if why then
    st.ok, st.msg = false, why
  else
    st.ok, st.msg = true, "OK"
    st.lastOk = os.date("%H:%M:%S")
  end
end

-- ---------- Hauptprogramm ----------

local function main()
  term.setBackgroundColor(colors.black)
  term.clear()
  term.setCursorPos(1, 1)
  if not http then
    printError("Die HTTP-API ist deaktiviert.")
    return
  end
  local okUrl, why = http.checkURL(CONFIG.haUrl)
  if not okUrl then
    printError("URL blockiert: " .. tostring(why))
    return
  end

  local st = { runs = 0, msg = "Starte ...", items = 0, total = 0, bytes = 0 }
  if CONFIG.core then
    local m = peripheral.find("modem", function(_, p) return p.isWireless() end)
    if m then
      st.modem = peripheral.getName(m)
      rednet.open(st.modem)
    end
  end

  draw(st)
  -- Ein einziger Timer: http.post verschluckt waehrend des Wartens andere
  -- Ereignisse, deshalb wird er erst nach jedem Senden neu gestellt.
  local step = CONFIG.interval
  if CONFIG.craftPoll > 0 and CONFIG.craftPoll < step then step = CONFIG.craftPoll end
  local nextFull = 0
  local timer = os.startTimer(0)
  while true do
    local ev, p1, p2, p3 = os.pullEventRaw()
    local stop = (ev == "terminate")
    if ev == "rednet_message" then handleRednet(p1, p2, p3) end

    if not stop and ((ev == "timer" and p1 == timer) or (ev == "key" and p1 == keys.u)) then
      if ev == "key" then os.cancelTimer(timer) end
      local ok, err
      if ev == "key" or os.epoch("utc") >= nextFull then
        st.runs = st.runs + 1
        ok, err = pcall(update, st)
        nextFull = os.epoch("utc") + CONFIG.interval * 1000
        if not ok and not tostring(err):find("Terminated") then
          st.ok, st.msg = false, "Fehler: " .. tostring(err)
        end
      else
        ok, err = pcall(poll, st)
      end
      if not ok and tostring(err):find("Terminated") then stop = true end
      if not stop then
        draw(st)
        timer = os.startTimer(step)
      end
    end

    if stop then
      term.setBackgroundColor(colors.black)
      term.setTextColor(colors.white)
      term.clear()
      term.setCursorPos(1, 1)
      print("Beendet. Home Assistant zeigt in 2 Minuten 'offline'.")
      return
    end
  end
end

main()
