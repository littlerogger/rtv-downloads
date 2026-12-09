"""Gera o guia de programação do RTV (epg/br.json) a partir de guias XMLTV públicos do Brasil.

Roda todo dia no GitHub Actions do repositório público rtv-downloads (que publica pelo GitHub Pages).
O app baixa o br.json e casa os canais da lista pelo NOME (normalizado, sem HD/FHD/4K etc.),
porque o "epg id" de muitas listas está vazio ou aponta para o canal errado.

Formato: {"v": <gerado em, ms>, "c": {"<nome normalizado>": <n>}, "p": [[[inicio_min, fim_min, titulo, descricao], ...], ...]}
(o canal aponta para a posição n da lista "p")
(minutos desde 1970, UTC). A função norm() tem que ser igual à I.epgNorm de meu-iptv/js/epg.js.
"""
import gzip, json, os, re, sys, time, unicodedata, urllib.request
from datetime import datetime, timezone

FONTES = [  # na ordem de preferência: a primeira que tiver o canal vale
    'https://raw.githubusercontent.com/limaalef/BrazilTVEPG/main/epg.xml',
    'https://epgshare01.online/epgshare01/epg_ripper_BR1.xml.gz',
    'https://epgshare01.online/epgshare01/epg_ripper_BR2.xml.gz',
]
HORAS = 30          # guarda das 2 h passadas até 30 h para frente
DESC = 160          # corta descrições longas (o arquivo fica bem menor)

QUAL = r'\b(fhd|uhd|hd|sd|4k|8k|h265|hevc|fullhd|alt|backup|local|sinal|op\d)\b'
def norm(s):
    s = unicodedata.normalize('NFD', (s or '').lower())
    s = ''.join(c for c in s if unicodedata.category(c) != 'Mn')
    s = re.sub(r'^[^/]{2,30}/[a-z]{2}\s+', '', s.strip())                 # "São Paulo/SP  Globo"
    s = re.sub(r'\[[^\]]*\]|\([^)]*\)', ' ', s)                   # [BR] (alt)
    s = re.sub(r'^\s*(br|bra|brasil|pt|pt-br)\s*[:|\-]\s*', '', s)  # "BR: Globo", "BR | Globo"
    s = s.replace('_', ' ')
    s = re.sub(QUAL, ' ', s)
    return re.sub(r'[^a-z0-9]', '', s)

ENT = {'amp': '&', 'lt': '<', 'gt': '>', 'quot': '"', 'apos': "'"}
def dec(s):
    s = re.sub(r'<!\[CDATA\[|\]\]>', '', s)
    def f(m):
        e = m.group(1)
        if e[0] == '#':
            try: return chr(int(e[2:], 16) if e[1] in 'xX' else int(e[1:]))
            except ValueError: return m.group(0)
        return ENT.get(e, m.group(0))
    return re.sub(r'&(#x?[0-9a-fA-F]+|\w+);', f, s).strip()

def quando(s):
    m = re.match(r'(\d{14})\s*([+-]\d{4})?', s or '')
    if not m: return 0
    t = datetime.strptime(m.group(1), '%Y%m%d%H%M%S').replace(tzinfo=timezone.utc).timestamp()
    if m.group(2):
        o = m.group(2); off = (int(o[1:3]) * 60 + int(o[3:5])) * 60
        t -= off if o[0] == '+' else -off
    return int(t // 60)

def baixa(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (RTV guia)'})
    b = urllib.request.urlopen(req, timeout=120).read()
    if b[:2] == b'\x1f\x8b': b = gzip.decompress(b)
    return b.decode('utf-8', 'replace')

def le(texto):
    """Devolve {nome_normalizado: [programas]} de um XMLTV."""
    nomes = {}  # id -> [nomes]
    for cid, corpo in re.findall(r'<channel\s+id="([^"]*)"[^>]*>(.*?)</channel>', texto, re.S):
        nomes[cid] = [dec(n) for n in re.findall(r'<display-name[^>]*>(.*?)</display-name>', corpo, re.S)] or [cid]
    agora = int(time.time() // 60); ini, fim = agora - 120, agora + HORAS * 60
    progs = {}
    for cab, corpo in re.findall(r'<programme\s([^>]*)>(.*?)</programme>', texto, re.S):
        g = lambda a: (re.search(a + r'="([^"]*)"', cab) or [None, ''])[1]
        s, e = quando(g('start')), quando(g('stop'))
        if not s or e < ini or s > fim: continue
        t = re.search(r'<title[^>]*>(.*?)</title>', corpo, re.S)
        d = re.search(r'<desc[^>]*>(.*?)</desc>', corpo, re.S)
        d = dec(d.group(1)) if d else ''
        if len(d) > DESC: d = d[:DESC].rsplit(' ', 1)[0] + '…'
        progs.setdefault(dec(g('channel')), []).append([s, e, dec(t.group(1)) if t else '', d])
    out = {}
    # canais repetidos por cidade (Globo de várias praças): fica São Paulo, senão o primeiro
    for cid, lista in progs.items():
        sp = any('são paulo' in n.lower() or 'sp_local' in n.lower() for n in nomes.get(cid, []))
        for n in nomes.get(cid, [cid]):
            k = norm(n)
            if len(k) < 2: continue
            if k not in out or (sp and not out[k][1]):
                out[k] = (sorted(lista), sp)
    return {k: v[0] for k, v in out.items()}

def main(saida):
    guia, progs = {}, []
    for u in FONTES:
        try:
            parte = le(baixa(u))
        except Exception as e:
            print('falhou', u, e); continue
        novos = 0
        vistos = {}  # o mesmo canal com vários nomes guarda os programas uma vez só
        for k, v in parte.items():
            if k in guia: continue
            i = vistos.get(id(v))
            if i is None: i = vistos[id(v)] = len(progs); progs.append(v)
            guia[k] = i; novos += 1
        print(u, len(parte), 'canais,', novos, 'novos')
    for k in list(guia):  # "aebr" também como "ae", "filmartsbr" como "filmarts"
        if k.endswith('br') and len(k) > 3 and k[:-2] not in guia: guia[k[:-2]] = guia[k]
    if len(guia) < 30: sys.exit('poucos canais, não publica')
    os.makedirs(os.path.dirname(saida) or '.', exist_ok=True)
    with open(saida, 'w', encoding='utf-8') as f:
        json.dump({'v': int(time.time() * 1000), 'c': guia, 'p': progs}, f, ensure_ascii=False, separators=(',', ':'))
    print('ok', len(guia), 'nomes,', os.path.getsize(saida) // 1024, 'KB')

if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'epg/br.json')
