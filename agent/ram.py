"""Leitura da RAM do Pokémon FireRed (EUA, versão 1.0, código BPRE).

Estes dados servem para logs e métricas. No modo "puro" o agente NUNCA
recebe nada daqui: ele só vê a tela e as próprias notas.

Endereços tirados do projeto de decompilação pret/pokefirered. Os blocos
de save mudam de lugar durante o jogo, por isso a posição é lida a partir
dos ponteiros gSaveBlock1Ptr/gSaveBlock2Ptr, e não de um endereço fixo.
"""

from __future__ import annotations

import struct

GAME_CODE = "BPRE"

SAVEBLOCK1_PTR = 0x03005008
SAVEBLOCK2_PTR = 0x0300500C
PARTY_COUNT = 0x02024029
PARTY = 0x02024284
PARTY_MON_SIZE = 100

SB1_POS = 0x0000          # s16 x, s16 y
SB1_LOCATION = 0x0004     # s8 mapGroup, s8 mapNum
SB1_MONEY = 0x0290        # u32, XOR com a chave do SaveBlock2
SB1_FLAGS = 0x0EE0
SB2_ENCRYPTION_KEY = 0x0F20
FLAG_BADGE01_GET = 0x820  # oito flags seguidas, uma por insígnia

EWRAM_START = 0x02000000
EWRAM_END = 0x02040000

# Nomes de alguns mapas (grupo, número) do FireRed, para os eventos.
# Os que não estão aqui aparecem como "grupo:número". Só (4, 1) foi conferido
# rodando o jogo; os outros vêm da decompilação e valem uma conferida.
MAP_NAMES = {
    (3, 0): "Pallet Town",
    (3, 1): "Viridian City",
    (3, 2): "Pewter City",
    (3, 3): "Cerulean City",
    (3, 19): "Route 1",
    (3, 20): "Route 2",
    (4, 0): "Casa do jogador 1F",
    (4, 1): "Casa do jogador 2F",
    (4, 2): "Casa do rival",
    (4, 3): "Laboratório do Prof. Oak",
    (1, 0): "Viridian Forest",
    (5, 4): "Centro Pokémon de Viridian",
    (6, 2): "Ginásio de Pewter",
}

# Tabela de caracteres da Gen 3 (só o necessário para apelidos).
_CHARS = {0x00: " ", 0xAB: "!", 0xAC: "?", 0xAD: ".", 0xAE: "-", 0xB4: "'"}
_CHARS.update({0xA1 + i: str(i) for i in range(10)})
_CHARS.update({0xBB + i: chr(ord("A") + i) for i in range(26)})
_CHARS.update({0xD5 + i: chr(ord("a") + i) for i in range(26)})


def decode_text(raw: bytes) -> str:
    out = []
    for b in raw:
        if b == 0xFF:
            break
        out.append(_CHARS.get(b, "?"))
    return "".join(out)


def map_name(group: int, num: int) -> str:
    return MAP_NAMES.get((group, num), f"{group}:{num}")


def read_state(emu) -> dict:
    """Lê o estado do jogo. Devolve {"ready": False} fora do mapa (título etc.)."""
    sb1 = emu.read32(SAVEBLOCK1_PTR)
    sb2 = emu.read32(SAVEBLOCK2_PTR)
    if not (EWRAM_START <= sb1 < EWRAM_END) or not (EWRAM_START <= sb2 < EWRAM_END):
        return {"ready": False}

    head = emu.read_range(sb1, 8)
    x, y, group, num = struct.unpack_from("<hhbb", head, 0)
    if group == 0 and num == 0 and x == 0 and y == 0:
        return {"ready": False}  # tela de título / introdução: o save ainda está vazio
    key = emu.read32(sb2 + SB2_ENCRYPTION_KEY)
    money = emu.read32(sb1 + SB1_MONEY) ^ key
    badge_byte = emu.read8(sb1 + SB1_FLAGS + (FLAG_BADGE01_GET >> 3))
    badges = bin(badge_byte).count("1")

    party_count = emu.read8(PARTY_COUNT)
    party = []
    if 0 < party_count <= 6:
        raw = emu.read_range(PARTY, PARTY_MON_SIZE * party_count)
        for i in range(party_count):
            mon = raw[i * PARTY_MON_SIZE:(i + 1) * PARTY_MON_SIZE]
            level = mon[0x54]
            hp, max_hp = struct.unpack_from("<HH", mon, 0x56)
            party.append({
                "nickname": decode_text(mon[0x08:0x12]),
                "level": level,
                "hp": hp,
                "max_hp": max_hp,
            })
    else:
        party_count = 0

    return {
        "ready": True,
        "map_group": group,
        "map_num": num,
        "map": map_name(group, num),
        "x": x,
        "y": y,
        "money": money if money < 10_000_000 else None,
        "badges": badges,
        "party_count": party_count,
        "party": party,
    }


def describe_for_prompt(state: dict) -> str:
    """Texto curto usado só no modo "assistido"."""
    if not state.get("ready"):
        return "Dados da RAM: fora do mapa (título, menu ou transição)."
    team = ", ".join(f"{m['nickname'] or '?'} nv{m['level']} {m['hp']}/{m['max_hp']}HP"
                     for m in state.get("party", [])) or "nenhum"
    return (f"Dados da RAM: mapa {state['map']}, posição ({state['x']},{state['y']}), "
            f"time: {team}, insígnias: {state['badges']}, dinheiro: {state.get('money')}.")
