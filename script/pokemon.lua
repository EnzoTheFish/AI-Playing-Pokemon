-- Ponte bidirecional entre mGBA 0.10.x e o agente Python.
-- Carregue este arquivo em Tools > Scripting > File > Load script.

-- O objeto global `script` nao existe em algumas builds do mGBA 0.10.x.
-- Descobre a pasta IPC testando os diretorios de trabalho mais comuns.
local function find_ipc_root()
    local candidates = { "ipc/", "../ipc/", "../../ipc/" }
    local source = debug.getinfo(1, "S").source or ""
    local loaded_path = source:match("^@(.+)$")
    local loaded_dir = loaded_path and loaded_path:match("^(.*)[/\\][^/\\]+$")
    if loaded_dir then
        table.insert(candidates, 1, loaded_dir .. "/../ipc/")
    end
    if script and script.dir then
        table.insert(candidates, 1, script.dir .. "/../ipc/")
    end

    for _, candidate in ipairs(candidates) do
        local probe_path = candidate .. ".pokemon_ai_probe.tmp"
        local probe = io.open(probe_path, "w")
        if probe then
            probe:write("ok")
            probe:close()
            os.remove(probe_path)
            return candidate
        end
    end

    error("Pokemon AI: pasta ipc nao encontrada. Inicie o mGBA por main.py.")
end

local root = find_ipc_root()
local state_path = root .. "state.json"
local state_temp_path = root .. "state.tmp"
local action_path = root .. "action.txt"
local screenshot_path = root .. "screen.png"
local screenshot_temp_path = root .. "screen.tmp.png"

local last_action_id = -1
local active_mask = 0
local frames_left = 0
local last_written_frame = -1

local key_bits = {
    A = 0, B = 1, SELECT = 2, START = 3, RIGHT = 4,
    LEFT = 5, UP = 6, DOWN = 7, R = 8, L = 9
}

local function read_action()
    local file = io.open(action_path, "r")
    if not file then return end
    local line = file:read("*l")
    file:close()
    if not line then return end

    local id_text, button, frames_text = line:match("^(%d+)|([A-Z]+)|(%d+)$")
    local id = tonumber(id_text)
    local frames = tonumber(frames_text)
    if not id or not frames or id == last_action_id then return end

    last_action_id = id
    frames_left = math.max(1, math.min(frames, 120))
    local bit = key_bits[button]
    active_mask = bit and (1 << bit) or 0
end

local function apply_keys()
    if frames_left > 0 then
        emu:setKeys(active_mask)
    else
        emu:setKeys(0)
    end
end

local function write_state()
    local frame = emu:currentFrame()
    if frame == last_written_frame or frame % 10 ~= 0 then return end
    last_written_frame = frame
    if frame % 30 == 0 then
        emu:screenshot(screenshot_temp_path)
        os.remove(screenshot_path)
        os.rename(screenshot_temp_path, screenshot_path)
    end

    -- Enderecos da versao americana de Pokemon FireRed usada neste projeto.
    local player_x = emu:read16(0x02031DBC)
    local player_y = emu:read16(0x02031DBE)
    local party_count = emu:read8(0x02024029)
    local keys = emu:getKeys()
    local title = emu:getGameTitle() or "Pokemon FireRed"
    title = title:gsub("[\\\"]", "")

    local party_parts = {}
    local readable_count = math.min(party_count, 6)
    for index = 0, readable_count - 1 do
        local base = 0x02024284 + index * 100
        party_parts[#party_parts + 1] = string.format(
            '{"slot":%d,"level":%d,"hp":%d,"maxHp":%d,"status":%d}',
            index + 1, emu:read8(base + 84), emu:read16(base + 86),
            emu:read16(base + 88), emu:read32(base + 80)
        )
    end

    local json = string.format(
        '{"frame":%d,"game":"%s","playerX":%d,"playerY":%d,' ..
        '"partyCount":%d,"party":[%s],"keys":%d,"lastActionId":%d}',
        frame, title, player_x, player_y, party_count, table.concat(party_parts, ","),
        keys, last_action_id
    )

    local file = io.open(state_temp_path, "w")
    if not file then return end
    file:write(json)
    file:close()
    os.remove(state_path)
    os.rename(state_temp_path, state_path)
end

local function after_frame()
    if frames_left > 0 then frames_left = frames_left - 1 end
    read_action()
    write_state()
end

callbacks:add("keysRead", apply_keys)
callbacks:add("frame", after_frame)
console:log("Pokemon AI: ponte IPC carregada em " .. root)
