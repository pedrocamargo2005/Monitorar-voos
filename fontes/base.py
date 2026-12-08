"""
Peças comuns a todas as fontes de preço.

Formato padrão de um VOO (um trecho):
    {"fonte", "companhia", "origem", "destino", "data", "saida", "chegada",
     "conexoes", "preco", "link"}
    - origem/destino: código do aeroporto (ex.: GRU, GIG)
    - saida/chegada: "HH:MM" (chegada pode ter "+1" quando cai no dia seguinte)
    - preco: em reais, por 1 adulto (None quando a fonte só informa o total da ida e volta)

Formato padrão de uma OFERTA (ida + volta):
    {"fonte", "ida": VOO, "volta": VOO, "total", "link"}
    A função `classificar` completa a oferta com cidade_ida, cidade_volta, tarde,
    mesma_cidade e dentro_do_limite.
"""
import re
import time
from pathlib import Path

DEBUG_DIR = Path(__file__).resolve().parent.parent / "debug"


class FonteBloqueada(Exception):
    """A fonte mostrou CAPTCHA / bloqueio anti-robô. Não tentamos contornar."""


SINAIS_DE_BLOQUEIO = [
    "captcha", "não sou um robô", "nao sou um robo", "i'm not a robot", "are you a robot",
    "você é um robô", "voce e um robo", "verify you are human", "verifique se você é humano",
    "confirme que você é humano", "press & hold", "pressione e segure", "access denied",
    "acesso negado", "unusual traffic", "tráfego incomum", "request blocked", "px-captcha",
    "bot detection", "please verify", "security check", "just a moment", "um momento…",
    "checking your browser", "verificando seu navegador", "verificando se você é humano",
]


def checar_bloqueio(page, texto=None):
    """Se a página for de CAPTCHA/bloqueio, levanta FonteBloqueada."""
    try:
        if texto is None:
            texto = page.evaluate("document.body ? document.body.innerText.slice(0, 5000) : ''")
        titulo = page.title()
    except Exception:  # noqa: BLE001
        return
    alvo = (titulo + "\n" + (texto or "")).lower()
    for sinal in SINAIS_DE_BLOQUEIO:
        if sinal in alvo:
            raise FonteBloqueada(f"página de verificação anti-robô ({sinal!r})")
    if page.locator("iframe[src*='captcha'], iframe[title*='captcha' i], #px-captcha").count():
        raise FonteBloqueada("página com CAPTCHA")


def salvar_print(page, nome):
    DEBUG_DIR.mkdir(exist_ok=True)
    seguro = "".join(c if c.isalnum() else "_" for c in nome)[:80]
    try:
        page.screenshot(path=str(DEBUG_DIR / f"{seguro}.png"), full_page=False)
    except Exception:  # noqa: BLE001
        pass


def hhmm(txt):
    """Normaliza horários: '9:05', '09h05', '21:30+1' -> 'HH:MM' (mantém o +1)."""
    if not txt:
        return ""
    m = re.search(r"(\d{1,2})[:h](\d{2})", str(txt))
    if not m:
        return ""
    base = f"{int(m.group(1)):02d}:{m.group(2)}"
    return base + ("+1" if re.search(r"\+\s*1", str(txt)) else "")


def preco_br(txt):
    """'R$ 1.326' / 'R$1.326,45' / 1326.45 -> 1326 (inteiro, arredondado)."""
    if txt is None:
        return None
    if isinstance(txt, (int, float)):
        return int(round(txt))
    s = re.sub(r"[^\d,\.]", "", str(txt))
    if not s:
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(".", "")
    try:
        return int(round(float(s)))
    except ValueError:
        return None


def voo(fonte, companhia, origem, destino, data, saida, chegada, conexoes, preco, link):
    return {
        "fonte": fonte, "companhia": (companhia or "").strip(), "origem": origem or "",
        "destino": destino or "", "data": data, "saida": hhmm(saida), "chegada": hhmm(chegada),
        "conexoes": int(conexoes or 0), "preco": preco, "link": link,
    }


def oferta(fonte, ida, volta, total, link):
    return {"fonte": fonte, "ida": ida, "volta": volta, "total": int(total), "link": link}


def novo_contexto(navegador):
    """Navegador comum, em português, sem truques para esconder que é automatizado."""
    return navegador.new_context(
        locale="pt-BR", timezone_id="America/Sao_Paulo",
        viewport={"width": 1366, "height": 900},
    )


def esperar(segundos):
    time.sleep(segundos)
