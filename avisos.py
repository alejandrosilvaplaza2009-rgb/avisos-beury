# Avisos Beury -> Telegram
# Revisa las notas que Chatea deja en cada chat y avisa al celular del dueño:
#   pedido nuevo en Dropi, novedad, chat que necesita asesor, errores del bot/Dropi,
#   e intención de compra que no llegó a Dropi en 30 min.
# Solo LEE Chatea. Corre en GitHub Actions (claves como secretos) o en el PC.
import json, os, re, sys, time, unicodedata, urllib.request, urllib.parse, traceback
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # corre con python -I
import meta_compras

if hasattr(time, 'tzset'):
    os.environ.setdefault('TZ', 'America/Bogota'); time.tzset()

BASE = os.path.dirname(os.path.abspath(__file__))
SECRETS = r'C:/Users/User/Documents/Dropshipping/PROYECTOS/BEURY/.secrets'
ESTADO = os.path.join(BASE, 'estado.json')
LOG = os.path.join(BASE, 'avisos.log')


def clave(env, archivo):
    v = os.environ.get(env)
    return v.strip() if v else open(os.path.join(SECRETS, archivo)).read().strip()


CHATEA_TOK = clave('CHATEA_TOKEN', 'chatea_token.txt')
TG_TOK = clave('TELEGRAM_BOT_TOKEN', 'telegram_bot_token.txt')
TG_CHAT = clave('TELEGRAM_CHAT_ID', 'telegram_chat_id.txt')

VENTANA_DIAS = 3          # chats con actividad reciente que se revisan
PRIMERA_VEZ_MIN = 20      # en la primera corrida solo avisa lo de los últimos 20 min
INTENCION_MIN = 30        # intención de compra sin pedido en Dropi después de 30 min


def log(msg):
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + msg + '\n')


def chatea(path):
    r = urllib.request.Request('https://chateapro.app/api' + path, headers={
        'Authorization': 'Bearer ' + CHATEA_TOK, 'Accept': 'application/json',
        'User-Agent': 'curl/8.5.0'})
    for i in range(3):
        try:
            return json.load(urllib.request.urlopen(r, timeout=40))
        except Exception:
            if i == 2:
                raise
            time.sleep(3)


def telegram(texto):
    data = json.dumps({'chat_id': int(TG_CHAT), 'text': texto[:4000],
                       'disable_web_page_preview': True}).encode('utf-8')
    r = urllib.request.Request(f'https://api.telegram.org/bot{TG_TOK}/sendMessage', data=data,
                               headers={'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(r, timeout=30)).get('ok')


def plano(t):
    """Quita las letras 'negrilla' unicode que usa Chatea (𝐏𝐞𝐝𝐢𝐝𝐨 -> Pedido)."""
    return unicodedata.normalize('NFKC', t or '')


def campo(txt, nombre):
    m = re.search(r'◆\s*' + nombre + r'\s*:\s*([^◆\n]+)', txt)
    return re.split(r'\s{2,}', m.group(1).strip())[0] if m else ''


def clasificar(txt):
    t = txt.lower()
    if 'pedido subido a dropi' in t:
        return 'pedido'
    if 'análisis de la novedad' in t or 'analisis de la novedad' in t:
        return 'novedad'
    if 'requiere a un asesor' in t or 'caso escalado a humano' in t:
        return 'asesor'
    if 'error al subir' in t or 'no se pudo subir' in t or ('dropi' in t and 'error' in t and 'falta información' not in t):
        return 'error_dropi'
    if 'direcci' in t and ('inválid' in t or 'invalid' in t or 'incomplet' in t or 'no válid' in t):
        return 'direccion'
    if 'algo salió mal' in t:
        return 'error_bot'
    if 'intención de compra' in t:
        return 'intencion'
    return None


def armar(tipo, txt, s):
    nombre = s.get('name') or 'Cliente'
    tel = s.get('phone') or ''
    cli = f'👤 {nombre}' + (f' · {tel}' if tel else '')
    if tipo == 'pedido':
        return ('🛒 PEDIDO NUEVO en Dropi\n' + cli +
                f"\n📦 {campo(txt, 'Producto/s')}\n💰 {campo(txt, 'Valor')} · {campo(txt, 'Método de pago')}"
                f"\n🚚 {campo(txt, 'Transportadora')}\n📍 {campo(txt, 'Dirección')}")
    if tipo == 'novedad':
        orig = re.search(r'Novedad original:\s*([^\n]+?)(?:\s*2️⃣|$)', txt)
        obs = re.search(r'Observaciones del repartidor:\s*(.+)$', txt, re.S)
        return ('📮 NOVEDAD en un pedido\n' + cli +
                (f'\n❗ {orig.group(1).strip()}' if orig else '') +
                (f'\n🗒 Repartidor: {obs.group(1).strip()[:300]}' if obs else '') +
                '\n➡️ Revisa Dropi y el chat para solucionarla.')
    if tipo == 'asesor':
        return ('🙋 UN CHAT NECESITA TU AYUDA\n' + cli +
                '\nLa IA dejó de responder y está esperando un asesor. Entra a Chatea.')
    if tipo in ('error_dropi', 'direccion'):
        titulo = '⚠️ ERROR AL SUBIR A DROPI' if tipo == 'error_dropi' else '⚠️ PROBLEMA CON LA DIRECCIÓN'
        return f'{titulo}\n{cli}\n{txt[:500]}'
    if tipo == 'error_bot':
        return f'⚠️ EL BOT FALLÓ EN UN CHAT\n{cli}\nRevisa la conversación en Chatea, puede que el cliente quedó sin respuesta.'
    return None


def main():
    estado = json.load(open(ESTADO, encoding='utf-8')) if os.path.exists(ESTADO) else {}
    vistos = dict.fromkeys(estado.get('vistos', []))
    intenciones = estado.get('intenciones', {})   # user_ns -> ts de la intención pendiente
    primera = not estado
    ultima_ts = estado.get('ultima_ts', 0)
    ahora = time.time()
    corte_primera = ahora - PRIMERA_VEZ_MIN * 60

    d = chatea('/subscribers?page=1')
    subs = list(d['data'])
    with ThreadPoolExecutor(8) as ex:
        for dd in ex.map(lambda p: chatea(f'/subscribers?page={p}'), range(2, d['meta']['last_page'] + 1)):
            subs += dd['data']
    lim = time.strftime('%Y-%m-%d', time.localtime(ahora - VENTANA_DIAS * 86400))
    cand = [s for s in subs if (s.get('last_interaction') or '') >= lim
            or any(l.get('name') == 'Sincronizado con Dropi' for l in s.get('labels') or [])]

    def leer(s):
        ns = s['user_ns']
        # Chatea entrega 10 mensajes por página (los más nuevos primero):
        # se leen páginas hasta llegar a lo ya revisado en la corrida anterior.
        desde = corte_primera if primera else ultima_ts - 600
        if not primera and (s.get('last_interaction') or '') < time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(desde)) \
                and ns not in intenciones:
            # sin actividad del cliente: basta la primera página (notas de novedad, etc.)
            max_pag = 1
        else:
            max_pag = 6
        msgs, error = [], False
        for pag in range(1, max_pag + 1):
            try:
                dd = chatea(f'/subscriber/chat-messages?user_ns={ns}&include_bot=1&include_note=1&include_system=1&page={pag}')
            except Exception as e:
                log(f'error leyendo {ns}: {e}'); error = True
                break
            lote = dd.get('data', [])
            msgs += lote
            if len(lote) < 10 or min(int(x.get('ts') or 0) for x in lote) < desde:
                break
        return None if (error and not msgs) else msgs

    with ThreadPoolExecutor(8) as ex:
        leidos = list(ex.map(leer, cand))

    enviados = 0
    meta_enviados = estado.get('meta_enviados', {})   # user_ns -> ts de la compra enviada a Meta
    compras_meta = []
    for s, msgs in zip(cand, leidos):
        if msgs is None:
            continue
        ns = s['user_ns']
        d = {'data': msgs}
        for m in sorted(d.get('data', []), key=lambda x: x.get('ts') or 0):
            if m.get('type') != 'note':
                continue
            mid = str(m.get('mid') or m.get('id'))
            if mid in vistos:
                continue
            vistos[mid] = None
            ts = int(m.get('ts') or 0)
            txt = plano(m.get('content'))
            tipo = clasificar(txt)
            if not tipo:
                continue
            if tipo == 'intencion':
                intenciones.setdefault(ns, ts)
                continue
            if tipo == 'pedido':
                intenciones.pop(ns, None)
                if ns not in meta_enviados and ahora - ts < 6 * 86400:
                    compras_meta.append((ns, meta_compras.evento(s, ts, campo(txt, 'Valor'))))
            if primera and ts < corte_primera:
                continue
            msg = armar(tipo, txt, s)
            if msg and telegram(msg):
                enviados += 1
                log(f'aviso {tipo} {s.get("name")}')
        # nota "Subiendo a Dropi" también cuenta como que sí siguió el proceso
        if ns in intenciones and any('subiendo' in plano(m.get('content')).lower() and int(m.get('ts') or 0) >= intenciones[ns]
                                     for m in d.get('data', []) if m.get('type') == 'note'):
            intenciones.pop(ns, None)

    # intención de compra sin pedido en Dropi
    subs_por_ns = {s['user_ns']: s for s in subs}
    for ns, ts in list(intenciones.items()):
        if ahora - ts > 7 * 86400:
            intenciones.pop(ns)
        elif ahora - ts > INTENCION_MIN * 60:
            s = subs_por_ns.get(ns, {})
            if not primera or ts >= corte_primera - INTENCION_MIN * 60:
                telegram('🟠 INTENCIÓN DE COMPRA SIN PEDIDO EN DROPI\n'
                         f"👤 {s.get('name', 'Cliente')} · {s.get('phone', '')}\n"
                         'El bot detectó que quiere comprar, pero el pedido no se subió a Dropi en 30 min. Revisa el chat.')
                enviados += 1
            intenciones.pop(ns)

    # compras a Meta (API de conversiones)
    meta_ok = 0
    for ns, ev in compras_meta:
        n, err = meta_compras.enviar(chatea, [ev])
        if n:
            meta_enviados[ns] = ev['event_time']; meta_ok += n
        else:
            log(f'meta FALLO compra: {err}')
            telegram(f'⚠️ No se pudo avisar a Meta una compra: {err}')
    meta_enviados = {k: v for k, v in meta_enviados.items() if ahora - v < 30 * 86400}

    estado = {'vistos': list(vistos)[-20000:], 'intenciones': intenciones, 'meta_enviados': meta_enviados,
              'ultima': time.strftime('%Y-%m-%d %H:%M:%S'), 'ultima_ts': int(ahora)}
    json.dump(estado, open(ESTADO, 'w', encoding='utf-8'), ensure_ascii=False)
    log(f'ok: {len(cand)} chats revisados, {enviados} avisos, {meta_ok} compras a Meta')


if __name__ == '__main__':
    if os.environ.get('PRUEBA') == 'si':
        telegram('✅ Prueba desde la nube (GitHub): los avisos de Beury están funcionando aunque el PC esté apagado.')
        sys.exit(0)
    try:
        main()
    except Exception:
        log('FALLO\n' + traceback.format_exc())
