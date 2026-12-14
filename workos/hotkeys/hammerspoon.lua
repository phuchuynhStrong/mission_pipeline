-- Hammerspoon global hotkeys for Factory WorkOS + Orca
-- Require from ~/.hammerspoon/init.lua:
--   dofile(os.getenv("HOME") .. "/orca/mission_pipeline/workos/hotkeys/hammerspoon.lua")

local factoryBin = os.getenv("HOME") .. "/.local/bin/factory"

-- Cmd+Shift+F: open or focus Factory standalone window
hs.hotkey.bind({ "cmd", "shift" }, "F", function()
  hs.task.new(factoryBin, nil, { "open" }):start()
end)

-- Cmd+Shift+O: focus Orca
hs.hotkey.bind({ "cmd", "shift" }, "O", function()
  hs.application.launchOrFocus("Orca")
end)
