"""Avisos pelo Discord (webhook). A URL do webhook vem do Secret DISCORD_WEBHOOK_URL."""
import json
import os
import time
import urllib.error
import urllib.request

LIMITE_DISCORD = 1900  # o Discord aceita até 2000 caracteres por mensagem


def _partes(texto):
    partes, atual = [], ""
    for bloco in texto.split("\n\n"):
        if len(atual) + len(bloco) + 2 > LIMITE_DISCORD and atual:
            partes.append(atual)
            atual = ""
        atual = (atual + "\n\n" + bloco) if atual else bloco
    if atual:
        partes.append(atual[:LIMITE_DISCORD])
    return partes


def enviar(texto, cfg, log=print):
    url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if not url:
        log("Aviso NÃO enviado: o Secret DISCORD_WEBHOOK_URL não está configurado.")
        log("---- texto do aviso ----\n" + texto + "\n------------------------")
        return False
    # ID para marcar (@): o Secret DISCORD_USER_ID tem prioridade sobre o config.json
    uid = (os.getenv("DISCORD_USER_ID") or str(cfg.get("discord_user_id") or "")).strip()
    if not uid.isdigit():
        uid = ""
    ok = True
    for n, parte in enumerate(_partes(texto)):
        corpo = {"content": (f"<@{uid}> " if uid and n == 0 else "") + parte,
                 "allowed_mentions": {"users": [uid] if uid else []},
                 "username": "Monitor de passagens"}
        req = urllib.request.Request(url, data=json.dumps(corpo).encode(), method="POST",
                                     headers={"Content-Type": "application/json",
                                              "User-Agent": "monitor-voos (GitHub Actions)"})
        for tentativa in range(3):
            try:
                urllib.request.urlopen(req, timeout=30)
                break
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    time.sleep(3)
                    continue
                log(f"Falha ao enviar para o Discord: HTTP {e.code}")  # nunca imprime a URL
                ok = False
                break
            except Exception as e:  # noqa: BLE001
                log(f"Falha ao enviar para o Discord: {type(e).__name__}")
                ok = False
                break
    if ok:
        log("Aviso enviado pelo Discord.")
    return ok
