# Envía a Meta (API de conversiones) cada compra confirmada en Chatea.
# Chatea dice "Compra ya reportada a Meta" pero nunca llega: este envío lo reemplaza.
# El token de Meta se lee de Chatea ([Integraciones] Datos de integracion) y nunca se imprime.
# Datos del cliente van cifrados (SHA-256) como pide Meta.
import hashlib, json, re, time, unicodedata, urllib.request, urllib.parse

GRAPH = 'https://graph.facebook.com/v21.0/'
_cfg = None


def _h(v):
    return hashlib.sha256(v.encode('utf-8')).hexdigest()


def _norm(t):
    t = unicodedata.normalize('NFKD', (t or '').strip().lower())
    return ''.join(c for c in t if not unicodedata.combining(c))


def config(chatea):
    """Lee dataset y token de Meta guardados en Chatea (una vez por corrida)."""
    global _cfg
    if _cfg is None:
        p, campos = 1, {}
        while True:
            d = chatea(f'/flow/bot-fields?page={p}')
            campos.update({x['name']: x['value'] for x in d['data']})
            if p >= d['meta']['last_page']:
                break
            p += 1
        _cfg = json.loads(campos['[Integraciones] Datos de integracion'])['meta_conversions_api']
    return _cfg


def campos_cliente(s):
    return {f.get('name'): f.get('value') for f in (s.get('custom_fields') or s.get('user_fields') or [])}


def evento(s, ts, valor_nota=''):
    cf = campos_cliente(s)
    tel = re.sub(r'\D', '', s.get('phone') or '')
    if tel and not tel.startswith('57') and len(tel) == 10:
        tel = '57' + tel
    ud = {'country': [_h('co')]}
    if tel:
        ud['ph'] = [_h(tel)]
    fn, ln = _norm(s.get('first_name')), _norm(s.get('last_name'))
    if fn:
        ud['fn'] = [_h(fn)]
    if ln:
        ud['ln'] = [_h(ln)]
    ciudad = re.sub(r'[^a-z]', '', _norm(cf.get('Ciudad')))
    if ciudad:
        ud['ct'] = [_h(ciudad)]
    ud['external_id'] = [_h(s['user_ns'])]
    valor = re.sub(r'\D', '', str(cf.get('Valor de la compra') or '')) or re.sub(r'\D', '', valor_nota or '')
    cd = {'currency': 'COP', 'value': float(valor or 0), 'order_id': s['user_ns']}
    props = {}
    if cf.get('[WhatsApp IA] ID del anuncio'):
        props['ad_id'] = str(cf['[WhatsApp IA] ID del anuncio'])
    if cf.get('Cantidad de productos'):
        props['cantidad'] = str(cf['Cantidad de productos'])
    cd.update(props)
    return {'event_name': 'Purchase', 'event_time': int(ts), 'event_id': f"compra-{s['user_ns']}-{int(ts)}",
            'action_source': 'chat', 'user_data': ud, 'custom_data': cd}


def enviar(chatea, eventos):
    """Devuelve (recibidos, error)."""
    if not eventos:
        return 0, None
    cfg = config(chatea)
    body = urllib.parse.urlencode({'data': json.dumps(eventos), 'access_token': cfg['token']}).encode()
    try:
        r = json.load(urllib.request.urlopen(GRAPH + cfg['dataset_id'] + '/events', data=body, timeout=30))
        return r.get('events_received', 0), None
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read().decode()).get('error', {})
            return 0, f"{e.code} {err.get('error_user_title') or err.get('message')}"
        except Exception:
            return 0, str(e.code)
    except Exception as e:
        return 0, type(e).__name__
