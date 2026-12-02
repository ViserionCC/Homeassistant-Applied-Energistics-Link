--[[
  Draconic Energy Core -> Ender Modem
  Version : 1.0

  Laeuft auf dem Computer am Energy Pylon. Liest den Core aus und schickt
  die Werte per Ender Modem an den ME-Computer (me_ha_bridge), der sie an
  Home Assistant weitergibt.

  Aufbau: Computer direkt an den Pylon (oder per Wired Modem + Kabel),
          Ender Modem an eine freie Seite. Als "startup.lua" speichern.
  Wichtig: Der Chunk muss geladen bleiben (Chunkloader), sonst kommen keine Daten.
]]

local CONFIG = {
  interval   = 5,                -- Sekunden zwischen den Sendungen
  protocol   = "draconic_core",  -- muss zum ME-Computer passen
  empfaenger = nil,              -- nil = an alle senden, sonst Computer-ID des ME-Computers
}

local VERSION = "1.0"

-- ---------- Hilfsfunktionen ----------

local function num(v) return tonumber(v) or 0 end

local function short(n)
  n = num(n)
  local units = { "", " K", " M", " G", " T", " P", " E" }
  local i, a = 1, math.abs(n)
  while a >= 1000 and i < #units do a, i = a / 1000, i + 1 end
  local s = string.format(i == 1 and "%.0f" or "%.2f", a):gsub("%.", ",")
  return (n < 0 and "-" or "") .. s .. units[i]
end

local function call(dev, name)
  if type(dev[name]) ~= "function" then return nil end
  local ok, res = pcall(dev[name])
  if ok then return res end
  return nil
end

local function findCore()
  for _, name in ipairs(peripheral.getNames()) do
    local p = peripheral.wrap(name)
    if p and type(p.getEnergyStored) == "function" and type(p.getMaxEnergyStored) == "function" then
      return p, name
    end
  end
  return nil
end

local function findModem()
  local m = peripheral.find("modem", function(_, p) return p.isWireless() end)
  if m then return peripheral.getName(m) end
  return nil
end

-- ---------- Anzeige ----------

local function col(c) return term.isColor() and c or colors.white end

local function header()
  term.setBackgroundColor(colors.black)
  term.clear()
  term.setCursorPos(1, 1)
  term.setBackgroundColor(term.isColor() and colors.purple or colors.gray)
  term.setTextColor(colors.white)
  term.clearLine()
  term.write(" Energy Core -> Ender Modem  v" .. VERSION)
  term.setBackgroundColor(colors.black)
end

local function row(y, label, value, c)
  term.setCursorPos(2, y)
  term.setTextColor(colors.lightGray)
  term.write(label)
  term.setCursorPos(16, y)
  term.setTextColor(c or colors.white)
  term.write(tostring(value))
end

local function bar(y, pct)
  local w = term.getSize()
  local len = w - 3
  local fill = math.floor(len * math.min(math.max(pct, 0), 100) / 100 + 0.5)
  if pct > 0 and fill == 0 then fill = 1 end
  term.setCursorPos(2, y)
  term.setBackgroundColor(col(colors.purple))
  term.write(string.rep(" ", fill))
  term.setBackgroundColor(colors.gray)
  term.write(string.rep(" ", len - fill))
  term.setBackgroundColor(colors.black)
end

local function showSetupHelp(missing)
  header()
  term.setCursorPos(1, 3)
  term.setTextColor(col(colors.orange))
  print(missing)
  term.setTextColor(colors.white)
  print("")
  print("Gefundene Peripherie:")
  for _, name in ipairs(peripheral.getNames()) do
    print("  " .. name .. "  (" .. tostring(peripheral.getType(name)) .. ")")
  end
  print("")
  print("Neuer Versuch in 10 Sekunden ...")
end

-- ---------- Hauptprogramm ----------

local prev, sentCount = nil, 0

while true do
  local core, coreName = findCore()
  local modem = findModem()

  if not core then
    showSetupHelp("Kein Energy Pylon gefunden. Computer direkt an den Pylon stellen oder per Wired Modem verbinden.")
    sleep(10)
  elseif not modem then
    showSetupHelp("Kein Ender Modem gefunden. Bitte an eine freie Seite des Computers setzen.")
    sleep(10)
  else
    if not rednet.isOpen(modem) then rednet.open(modem) end

    local d = {
      stored   = num(call(core, "getEnergyStored")),
      max      = num(call(core, "getMaxEnergyStored")),
      transfer = tonumber(call(core, "getTransferPerTick")),
      time     = os.epoch("utc"),
    }
    -- Kein getTransferPerTick? Dann aus der Aenderung berechnen
    if d.transfer == nil and prev and d.time > prev.time then
      d.transfer = (d.stored - prev.stored) / ((d.time - prev.time) / 50)
    end
    prev = d

    local msg = { stored = d.stored, max = d.max, transfer = d.transfer, sender = os.getComputerID() }
    if CONFIG.empfaenger then
      rednet.send(CONFIG.empfaenger, msg, CONFIG.protocol)
    else
      rednet.broadcast(msg, CONFIG.protocol)
    end
    sentCount = sentCount + 1

    local pct = d.max > 0 and d.stored / d.max * 100 or 0
    header()
    row(3, "Gespeichert", short(d.stored) .. "RF", col(colors.magenta))
    row(4, "Kapazit\228t", short(d.max) .. "RF")
    row(5, "F\252llstand", string.format("%.6f %%", pct))
    bar(6, pct)
    if d.transfer then
      row(8, "Transfer", (d.transfer >= 0 and "+" or "") .. short(d.transfer) .. "RF/t",
        d.transfer >= 0 and col(colors.lime) or col(colors.red))
    else
      row(8, "Transfer", "wird berechnet ...", colors.gray)
    end
    row(10, "Pylon", coreName)
    row(11, "Ender Modem", modem)
    row(12, "Gesendet", sentCount .. "x, zuletzt " .. os.date("%H:%M:%S"))
    if d.max == 2147483647 then
      term.setCursorPos(2, 14)
      term.setTextColor(col(colors.orange))
      term.write("Achtung: Werte bei 2,1 G begrenzt")
    end
    term.setTextColor(colors.white)
    sleep(CONFIG.interval)
  end
end
