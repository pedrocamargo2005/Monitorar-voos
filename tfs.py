"""Monta o endereço de busca do Google Voos (parâmetro tfs) para um ou mais aeroportos."""
import base64
def _v(n):
    out=b""
    while True:
        b=n&0x7f; n>>=7
        if n: out+=bytes([b|0x80])
        else: return out+bytes([b])
def _f(num, wire, payload):
    key=_v((num<<3)|wire)
    if wire==0: return key+_v(payload)
    if isinstance(payload,str): payload=payload.encode()
    return key+_v(len(payload))+payload
def aeroporto(cod): return _f(1,0,1)+_f(2,2,cod)
def trecho(data, origens, destinos):
    b=_f(2,2,data)
    for o in origens: b+=_f(13,2,aeroporto(o))
    for d in destinos: b+=_f(14,2,aeroporto(d))
    return b
def tfs(trechos, ida_e_volta=False):
    b=b"".join(_f(3,2,trecho(*t)) for t in trechos)
    b+=_f(8,0,1)+_f(9,0,1)+_f(19,0,1 if ida_e_volta else 2)
    return base64.urlsafe_b64encode(b).decode().rstrip("=")
def url(trechos, ida_e_volta=False):
    return f"https://www.google.com/travel/flights/search?tfs={tfs(trechos, ida_e_volta)}&hl=pt-BR&gl=BR&curr=BRL"
