-- bridge.lua: ponte entre o mGBA e o agente em Python.
--
-- Roda DENTRO do mGBA (0.10 ou mais novo). Abre um servidor TCP em
-- 127.0.0.1 e aceita um comando por linha, respondendo uma linha
-- "OK ..." ou "ERR ...". Comandos:
--
--   PING                         -> OK <frame>
--   PRESS <hold> <wait> <K,K,..> -> aperta cada botão por <hold> frames,
--                                   solta por <wait> frames; OK <frame>
--                                   (K: A B SELECT START RIGHT LEFT UP DOWN R L WAIT)
--   WAIT <frames>                -> OK <frame>
--   SCREENSHOT <caminho>         -> salva PNG da tela; OK
--   READ <8|16|32> <endereco>    -> OK <valor em decimal>
--   READRANGE <endereco> <n>     -> OK <bytes em hexadecimal>
--   SAVESTATE <caminho>          -> OK | ERR
--   LOADSTATE <caminho>          -> OK | ERR
--   INFO                         -> OK <codigo do jogo> <titulo>
--   RECORD <n> <pasta>           -> grava 1 a cada <n> frames em <pasta>/0000001.png
--                                   enquanto houver PRESS/WAIT em andamento; OK <seq>
--   RECORD OFF                   -> para de gravar; OK <seq>
--   RECPOS                       -> OK <seq> (quantos frames já foram gravados)
--
-- Variáveis de ambiente (opcionais):
--   BRIDGE_PORT      porta TCP (padrão 8888)
--   BRIDGE_LOCKSTEP  "1" pausa o jogo enquanto espera o próximo comando.
--                    Use no modo sem tela (mgba-headless); na janela
--                    normal deixe desligado para a imagem não congelar.

local PORT = tonumber(os.getenv and os.getenv("BRIDGE_PORT") or nil) or 8888
local LOCKSTEP = (os.getenv and os.getenv("BRIDGE_LOCKSTEP") == "1") or false

local KEYS = {
	A = C.GBA_KEY.A, B = C.GBA_KEY.B, SELECT = C.GBA_KEY.SELECT,
	START = C.GBA_KEY.START, RIGHT = C.GBA_KEY.RIGHT, LEFT = C.GBA_KEY.LEFT,
	UP = C.GBA_KEY.UP, DOWN = C.GBA_KEY.DOWN, R = C.GBA_KEY.R, L = C.GBA_KEY.L,
}

local server = nil
local client = nil
local inbuf = ""
local frames = 0

-- Gravação da gameplay (frames em PNG, para virar vídeo depois).
local rec = nil   -- { dir = "...", every = n }
local recSeq = 0

-- Ação em andamento (PRESS ou WAIT), avançada a cada frame.
local action = nil
local heldMask = 0

local function log(msg)
	if console then console:log("[bridge] " .. msg) end
end

local function send(line)
	if client then
		client:send(line .. "\n")
	end
end

local function dropClient(reason)
	if client then
		log("cliente desconectado (" .. tostring(reason) .. ")")
		client:close()
	end
	client = nil
	inbuf = ""
	action = nil
	heldMask = 0
end

local function trim(s)
	return (s:gsub("^%s+", ""):gsub("%s+$", ""))
end

local function readRange(addr, len)
	if emu.readRange then
		return emu:readRange(addr, len)
	end
	local t = {}
	for i = 0, len - 1 do
		t[#t + 1] = string.char(emu:read8(addr + i))
	end
	return table.concat(t)
end

-- Comandos que respondem na hora. Devolve a resposta, ou nil quando o
-- comando começou uma ação que leva vários frames.
local function handle(line)
	local cmd, rest = line:match("^(%S+)%s*(.*)$")
	if not cmd then return nil end
	cmd = cmd:upper()

	if cmd == "PING" then
		return "OK " .. frames
	elseif cmd == "INFO" then
		local code = emu.getGameCode and emu:getGameCode() or "?"
		local title = emu.getGameTitle and emu:getGameTitle() or "?"
		return "OK " .. code .. " " .. title
	elseif cmd == "PRESS" then
		local hold, wait, list = rest:match("^(%d+)%s+(%d+)%s+(%S+)$")
		if not hold then return "ERR uso: PRESS <hold> <wait> <K,K>" end
		local seq = {}
		for name in list:gmatch("[^,]+") do
			name = name:upper()
			if name ~= "WAIT" and KEYS[name] == nil then
				return "ERR botao desconhecido: " .. name
			end
			seq[#seq + 1] = name
		end
		if #seq == 0 then return "ERR nenhum botao" end
		action = { seq = seq, idx = 1, hold = tonumber(hold), wait = tonumber(wait), phase = "start", left = 0 }
		return nil
	elseif cmd == "WAIT" then
		local n = tonumber(rest)
		if not n or n < 0 then return "ERR uso: WAIT <frames>" end
		action = { seq = { "WAIT" }, idx = 1, hold = 0, wait = n, phase = "start", left = 0 }
		return nil
	elseif cmd == "RECORD" then
		if rest:upper() == "OFF" then
			rec = nil
			return "OK " .. recSeq
		end
		local every, dir = rest:match("^(%d+)%s+(.+)$")
		if not every or tonumber(every) < 1 then return "ERR uso: RECORD <n> <pasta> | RECORD OFF" end
		rec = { every = tonumber(every), dir = trim(dir) }
		recSeq = 0
		return "OK " .. recSeq
	elseif cmd == "RECPOS" then
		return "OK " .. recSeq
	elseif cmd == "SCREENSHOT" then
		local path = trim(rest)
		if path == "" then return "ERR falta o caminho" end
		emu:screenshot(path)
		return "OK"
	elseif cmd == "READ" then
		local width, addr = rest:match("^(%d+)%s+(%S+)$")
		addr = tonumber(addr or "")
		if not addr then return "ERR uso: READ <8|16|32> <endereco>" end
		if width == "8" then return "OK " .. emu:read8(addr)
		elseif width == "16" then return "OK " .. emu:read16(addr)
		elseif width == "32" then return "OK " .. emu:read32(addr)
		end
		return "ERR largura invalida"
	elseif cmd == "READRANGE" then
		local addr, len = rest:match("^(%S+)%s+(%d+)$")
		addr = tonumber(addr or "")
		len = tonumber(len or "")
		if not addr or not len or len > 4096 then return "ERR uso: READRANGE <endereco> <n<=4096>" end
		local bytes = readRange(addr, len)
		return "OK " .. (bytes:gsub(".", function(c) return string.format("%02x", c:byte()) end))
	elseif cmd == "SAVESTATE" then
		local path = trim(rest)
		if path == "" then return "ERR falta o caminho" end
		if emu:saveStateFile(path) then return "OK" end
		return "ERR falha ao salvar " .. path
	elseif cmd == "LOADSTATE" then
		local path = trim(rest)
		if path == "" then return "ERR falta o caminho" end
		if emu:loadStateFile(path) then return "OK" end
		return "ERR falha ao carregar " .. path
	end
	return "ERR comando desconhecido: " .. cmd
end

-- Lê o que chegou e executa comandos até começar uma ação de vários frames.
local function pump()
	if not client then return end
	while client:hasdata() do
		local data, err = client:receive(4096)
		if not data then
			dropClient(err)
			return
		end
		inbuf = inbuf .. data
	end
	while not action do
		local line, after = inbuf:match("^([^\n]*)\n(.*)$")
		if not line then break end
		inbuf = after
		line = trim(line)
		if line ~= "" then
			local ok, reply = pcall(handle, line)
			if not ok then
				send("ERR " .. tostring(reply))
			elseif reply then
				send(reply)
			end
		end
	end
end

local function acceptClient()
	if client or not server then return end
	if not server:hasdata() then return end
	local sock, err = server:accept()
	if not sock or err then return end
	client = sock
	inbuf = ""
	log("cliente conectado")
end

-- No modo lockstep, segura o frame até chegar um comando.
local function waitForWork()
	if not LOCKSTEP or action then return end
	local target = client or server
	if not target or not target._s or not target._s.select then return end
	while true do
		local r = target._s:select(1000)
		if r ~= 0 then break end
	end
end

-- Avança a ação em andamento por um frame.
local function step()
	if not action then return end
	if action.phase == "start" then
		local name = action.seq[action.idx]
		heldMask = 0
		if name ~= "WAIT" then
			heldMask = 1 << KEYS[name]
			action.phase = "hold"
			action.left = action.hold
		else
			action.phase = "release"
			action.left = action.hold + action.wait
		end
	end
	if action.phase == "hold" then
		action.left = action.left - 1
		if action.left <= 0 then
			heldMask = 0
			action.phase = "release"
			action.left = action.wait
		end
		return
	end
	if action.phase == "release" then
		if action.left > 0 then
			action.left = action.left - 1
			return
		end
		action.idx = action.idx + 1
		if action.idx > #action.seq then
			action = nil
			heldMask = 0
			send("OK " .. frames)
		else
			action.phase = "start"
			step()
		end
	end
end

local function onFrame()
	frames = frames + 1
	if rec and action and frames % rec.every == 0 then
		recSeq = recSeq + 1
		emu:screenshot(string.format("%s/%07d.png", rec.dir, recSeq))
	end
	if not client then
		if LOCKSTEP and server and server._s and server._s.select then
			while not server:hasdata() do server._s:select(1000) end
		end
		acceptClient()
	end
	step()
	if client and not action then
		waitForWork()
		pump()
		-- Um PRESS que acabou de começar já conta este frame.
		if action and action.phase == "start" then step() end
	end
end

-- O jogo lê os botões aqui; somamos o botão da ação atual e tiramos o
-- que nós mesmos tínhamos apertado antes (sem mexer no teclado de quem
-- estiver olhando a janela).
local applied = 0
local function onKeysRead()
	if applied ~= 0 and applied ~= heldMask then
		emu:clearKeys(applied & ~heldMask)
	end
	if heldMask ~= 0 then emu:addKeys(heldMask) end
	applied = heldMask
end

server = socket.bind("127.0.0.1", PORT)
if not server then
	log("não consegui abrir a porta " .. PORT)
else
	local ok, err = server:listen()
	if err then
		log("erro ao escutar na porta " .. PORT .. ": " .. tostring(err))
		server = nil
	else
		log("escutando em 127.0.0.1:" .. PORT .. (LOCKSTEP and " (lockstep)" or ""))
	end
end

callbacks:add("frame", onFrame)
callbacks:add("keysRead", onKeysRead)
