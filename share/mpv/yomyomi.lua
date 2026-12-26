--[[
yomyomi.lua: what is said in a Japanese or Hebrew video, as text over the picture.

Ctrl+u  on or off (another key: "KEY script-binding yomyomi/toggle" in input.conf). While it is on:
  Ctrl+Left, Ctrl+Right   the line before or after this one
  Ctrl+Up                 this line again
  t                       the translation on or off
  Alt+u                   the other language, if the wrong one was heard
  Alt+l                   the lyrics of a song: asks lrclib.net for the title and the singer
  r, R                    the text higher or lower, kept for the videos of a folder;
                          otherwise it goes above subtitles that are part of the picture
  F, G                    the text smaller or larger (mpv's own keys for subtitles)
  z, Z                    subtitles and lyrics earlier or later (mpv's own keys too)

The mouse on the text pauses the video and explains the words, as pausing does.
~/.local/share/yomyomi/strip.py is the window and does all the work; this
script starts it and gives it the keys. Other scripts get the message
"yomyomi-active yes" or "no": one that fills the graphics memory, such as an
upscaler, can stop meanwhile.
--]]
local mp = require "mp"
local utils = require "mp.utils"

local KEYS = {["Ctrl+LEFT"] = "before", ["Ctrl+RIGHT"] = "after", ["Ctrl+UP"] = "again", ["t"] = "translation",
              ["Alt+u"] = "language", ["Alt+l"] = "lyrics"}
local STEPS = {["r"] = -4, ["R"] = 4}
local SIZES = {["F"] = -0.1, ["G"] = 0.1}
local BASE = os.getenv("YOMYOMI_BASE") or ""  -- the variable is for trials on a copy
if BASE == "" then BASE = os.getenv("HOME") .. "/.local/share/yomyomi" end
local STATE = os.getenv("XDG_STATE_HOME") or ""  -- empty is the same as not set
STATE = (STATE ~= "" and STATE or os.getenv("HOME") .. "/.local/state") .. "/yomyomi/"
local HEIGHTS, SIZE = STATE .. "heights.json", STATE .. "strip-size"
local CHANGED = {"sub-pos", "sub-scale", "sub-visibility", "watch-later-options", "force-window"}  -- while the text is on
local running, leaving, again  -- strip.py; whether it was told to end; whether it is wanted once more after that
local own_socket
local before  -- before: the values of these without it, and script-opts, which strip.py changes for some live streams

local hashed, hash

local function folder()  -- its SHA-256, so that no name is stored; nil for streams
    local path = mp.get_property("path", "")
    if path == "" or path:find("^%a[%w+.-]*://") then return nil end
    local name = utils.split_path(utils.join_path(mp.get_property("working-directory", ""), path))
    if name ~= hashed then
        local said = mp.command_native({name = "subprocess", playback_only = false, capture_stdout = true,
                                        args = {"sha256sum"}, stdin_data = name})
        hashed, hash = name, said and said.status == 0 and said.stdout:match("^%x+") or nil
    end
    return hash
end

local function heights()
    local file = io.open(HEIGHTS)
    local kept = file and utils.parse_json(file:read("*a"))
    if file then file:close() end
    return type(kept) == "table" and kept or {}
end

local function move(by)
    local height = math.max(20, math.min(100, mp.get_property_number("sub-pos", 100) + by))
    mp.set_property_number("sub-pos", height)
    mp.set_property_native("user-data/yomyomi/chosen", true)
    local here, kept = folder(), heights()
    if not here then return end
    kept[here] = height
    local text = utils.format_json(kept)
    local file = text and io.open(HEIGHTS, "w")
    if file then file:write(text); file:close() end
end

local function resize(by)
    local size = math.max(0.4, math.min(2.5, mp.get_property_number("sub-scale", 1) + by))
    mp.set_property_number("sub-scale", size)
    local file = io.open(SIZE, "w")
    if file then file:write(string.format("%.1f", size)); file:close() end
end

local function kept_size()
    local file = io.open(SIZE)
    local size = file and tonumber(file:read("*l") or "")
    if file then file:close() end
    mp.set_property_number("sub-scale", size or before["sub-scale"])
end

local function kept_height()
    local here = folder()
    local height = here and tonumber(heights()[here])
    mp.set_property_native("user-data/yomyomi/chosen", height ~= nil)  -- else strip.py goes above subtitles in the picture
    mp.set_property_number("sub-pos", height or before["sub-pos"])
end

local function finished(crashed)
    running = nil
    mp.unregister_event(kept_height)
    for _, name in ipairs(CHANGED) do mp.set_property_native(name, before[name]) end
    if crashed then  -- what strip.py takes back itself otherwise
        mp.commandv("dump-cache", "0", "no", "")
        mp.set_property_native("script-opts", before["script-opts"])
        if mp.get_property_native("user-data/yomyomi/holds") then mp.set_property_native("pause", false) end
    end
    mp.del_property("user-data/yomyomi")
    for _, name in pairs(KEYS) do mp.remove_key_binding("yomyomi-" .. name) end
    for _, keys in ipairs({STEPS, SIZES}) do
        for key in pairs(keys) do mp.remove_key_binding("yomyomi-" .. key) end
    end
    mp.commandv("script-message", "yomyomi-active", "no")
end

local start
start = function()
    local socket = mp.get_property("input-ipc-server", "")
    if socket == "" then
        local own = os.getenv("XDG_RUNTIME_DIR") or mp.command_native({"expand-path", "~~home/"})  -- nobody else's
        socket = utils.join_path(own, "yomyomi-mpv-" .. utils.getpid())
        mp.set_property("input-ipc-server", socket)
        own_socket = socket
    end
    socket = mp.command_native({"expand-path", socket})  -- ~/ in mpv.conf
    mp.commandv("script-message", "yomyomi-active", "yes")
    for key, name in pairs(KEYS) do
        mp.add_forced_key_binding(key, "yomyomi-" .. name, function() mp.commandv("script-message", "yomyomi", name) end)
    end
    for key, by in pairs(STEPS) do
        mp.add_forced_key_binding(key, "yomyomi-" .. key, function() move(by) end, {repeatable = true})
    end
    for key, by in pairs(SIZES) do
        mp.add_forced_key_binding(key, "yomyomi-" .. key, function() resize(by) end, {repeatable = true})
    end
    mp.flush_keybindings()  -- or they wait until the script has nothing else to do, and mpv's own r and R answer
    before = {["script-opts"] = mp.get_property_native("script-opts")}
    for _, name in ipairs(CHANGED) do before[name] = mp.get_property_native(name) end
    local remembered = {}  -- or mpv would keep the height and the hidden subtitles for this video
    for _, name in ipairs(before["watch-later-options"]) do
        if name ~= "sub-pos" and name ~= "sub-scale" and name ~= "sub-visibility" then remembered[#remembered + 1] = name end
    end
    mp.set_property_native("watch-later-options", remembered)
    mp.set_property_native("sub-visibility", false)
    mp.set_property_native("force-window", "yes")  -- songs have none, and the text is shown over it
    mp.register_event("file-loaded", kept_height)
    kept_height()
    kept_size()
    mp.osd_message("yomyomi: starting …\npause: words and grammar    t: translation    r, R: higher, lower    F, G: smaller, larger\nAlt+l: lyrics of a song, from lrclib.net", 5)
    running = mp.command_native_async({
        name = "subprocess", playback_only = false, capture_stderr = true, capture_size = 4096,
        args = {"/usr/bin/python3", BASE .. "/strip.py", socket, tostring(utils.getpid())},
    }, function(_, result)
        finished(not result or result.status ~= 0)
        if leaving and again then
            leaving, again = false, false
            return start()
        end
        leaving, again = false, false
        if result and result.status ~= 0 and not result.killed_by_us then
            mp.osd_message("yomyomi ended: " .. ((result.stderr or ""):match("([^\n]+)\n*$") or "error " .. result.status), 8)
        end
    end)
end

mp.add_key_binding("Ctrl+u", "toggle", function()
    if not running then
        start()
    elseif leaving then
        again = not again
    else
        leaving = true
        if mp.get_property_native("user-data/yomyomi/on") then
            mp.commandv("script-message", "yomyomi", "quit")
        else  -- it does not listen yet
            mp.abort_async_command(running)
        end
    end
end)

mp.register_event("shutdown", function()
    if own_socket then os.remove(own_socket) end
end)
