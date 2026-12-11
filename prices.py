"""Реальные цены: публичные страницы Регарда, без ключей и сторонних библиотек."""
import gzip
import json
import re
import time
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / 'data' / 'shop_prices.json'
BINDINGS = ROOT / 'data' / 'shop_bindings.json'
CATEGORIES = {
    'процессор': 'https://www.regard.ru/catalog/1001/processory',
    'плата': 'https://www.regard.ru/catalog/1000/materinskie-platy',
    'озу': 'https://www.regard.ru/catalog/1010/operativnaya-pamyat',
    'видеокарта': 'https://www.regard.ru/catalog/1013/videokarty',
    'БП': 'https://www.regard.ru/catalog/1225/bloki-pitaniya',
    'SSD': 'https://www.regard.ru/catalog/1015/nakopiteli-ssd',
    'корпус': 'https://www.regard.ru/catalog/1032/korpusa',
    'кулер': 'https://www.regard.ru/catalog/5162/kulery-dlya-processorov',
}
CATEGORY_IDS = {1001:'процессор',1000:'плата',1010:'озу',1013:'видеокарта',
                1225:'БП',1015:'SSD',1032:'корпус',5162:'кулер'}
MAX_AGE_HOURS = 24


def now_utc():
    return datetime.now(timezone.utc)


def load_json(path, default):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def write_json(path, data):
    # Неполная загрузка не должна испортить предыдущий кэш.
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    temporary.replace(path)


def money(kopecks):
    return f'{kopecks // 100}.{kopecks % 100:02d}'


def kopecks(value):
    try:
        amount = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError('Не распознана цена') from error
    if not amount.is_finite() or amount <= 0 or amount != amount.quantize(Decimal('0.01')):
        raise ValueError('Нужна положительная цена с точностью до копейки')
    return int(amount * 100)


def validate_url(url, product_only=False):
    parts = urlparse(url)
    if parts.scheme != 'https' or parts.hostname not in ['regard.ru','www.regard.ru']:
        raise ValueError('Нужна HTTPS-ссылка магазина regard.ru')
    if parts.username or parts.password or parts.port not in [None,443]:
        raise ValueError('Некорректная ссылка магазина')
    if product_only and not re.match(r'^/product/\d+/[^/]+/?$', parts.path):
        raise ValueError('Нужна ссылка на карточку /product/номер/название')
    return url


def download(url):
    validate_url(url)
    request = Request(url, headers={'User-Agent':'Mozilla/5.0 (compatible; UniversityLabPriceReader/1.0)',
                                   'Accept':'text/html','Accept-Encoding':'gzip'})
    with urlopen(request, timeout=20) as response:
        validate_url(response.geturl())
        raw = response.read(8*1024*1024+1)
        if len(raw)>8*1024*1024:
            raise ValueError('Страница превышает ограничение 8 МБ')
        charset = response.headers.get_content_charset() or 'utf-8'
    if raw[:2] == b'\x1f\x8b':
        raw = gzip.decompress(raw)
        if len(raw)>12*1024*1024:
            raise ValueError('Распакованная страница слишком велика')
    return raw.decode(charset, errors='replace')


class PageData(HTMLParser):
    """Берём опубликованные данные страницы, не произвольные числа из HTML."""
    def __init__(self):
        super().__init__()
        self.inside = False
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag == 'script' and dict(attrs).get('id') == '__NEXT_DATA__':
            self.inside = True

    def handle_endtag(self, tag):
        if tag == 'script':
            self.inside = False

    def handle_data(self, data):
        if self.inside:
            self.text.append(data)


def parse_page(html, source_url, fetched_at=None):
    validate_url(source_url)
    parser = PageData()
    parser.feed(html)
    if not parser.text:
        raise ValueError('Нет данных товаров. Возможно, сайт показал проверку или изменил формат.')
    data = json.loads(''.join(parser.text))
    found = {}
    stamp = fetched_at or now_utc().isoformat()
    def walk(value):
        if isinstance(value, dict):
            required = ['id','full_title','seo_url','price','category_id_char']
            if all(k in value for k in required):
                kind = CATEGORY_IDS.get(value['category_id_char'])
                if kind:
                    try:
                        amount = kopecks(value['price'])
                    except (ValueError,TypeError):
                        amount = None
                    url = 'https://www.regard.ru/product/' + str(value['id']) + '/' + str(value['seo_url'])
                    found[str(value['id'])] = {
                        'id':str(value['id']), 'kind':kind,
                        'title':unescape(value['full_title']),
                        'brief':unescape(re.sub('<[^>]+>', '', value.get('brief') or '')),
                        'vendor_code':value.get('vendorcode'),
                        'price_kopecks':amount, 'currency':'RUB', 'url':url,
                        'source_page':source_url, 'store':'Регард',
                        'fetched_at':stamp, 'region':'Регион сайта по умолчанию',
                        'preorder':bool(value.get('preorder')),
                        'hidden':value.get('show_flag')==0,
                        'availability':'Не проверено отдельно',
                    }
            for child in value.values():
                walk(child)
        elif isinstance(value,list):
            for child in value:
                walk(child)
    walk(data)
    if not found:
        raise ValueError('Товары не найдены: кэш не изменён')
    return list(found.values())


def fetch_product(url):
    validate_url(url,product_only=True)
    product_id = urlparse(url).path.split('/')[2]
    offers = parse_page(download(url),url)
    # Рекомендованные товары на той же странице не подменяют запрошенную карточку.
    exact = next((x for x in offers if x['id']==product_id),None)
    if exact is None:
        raise ValueError('В ответе отсутствует запрошенный артикул')
    return exact


def merge_offers(offers):
    cache = load_json(CACHE,{'version':1,'offers':{}})
    for offer in offers:
        cache['offers'][offer['id']] = offer
    cache['updated_at'] = now_utc().isoformat()
    write_json(CACHE,cache)
    return cache


def refresh_bound(progress=print):
    bindings = load_json(BINDINGS,{})
    urls = sorted({x['url'] for x in bindings.values()})
    if not urls:
        progress('Сначала привяжите хотя бы один товар.')
    results = []
    for i,url in enumerate(urls):
        if i:
            time.sleep(1)
        try:
            offer = fetch_product(url)
            merge_offers([offer])
            results.append({'url':url,'status':'ok','id':offer['id']})
            progress(offer['title'] + ': ' + (money(offer['price_kopecks'])+' руб.' if offer['price_kopecks'] else 'цена отсутствует'))
        except (OSError,ValueError) as error:
            # Ошибка сохраняется отдельно; прежнее время цены не обновляется.
            results.append({'url':url,'status':'error','error':str(error)})
            progress('Не обновлено: ' + url + ' - ' + str(error))
    write_json(ROOT/'results/price_update.json',{'checked_at':now_utc().isoformat(),'results':results})
    return results


def refresh_selection(selection, progress=print):
    """Обновляем только точные карточки выбранной сборки, без обхода всего каталога."""
    bindings=load_json(BINDINGS,{})
    results=[]
    for kind,model in selection.items():
        if kind not in CATEGORIES or (kind=='видеокарта' and model=='Без отдельной видеокарты'):
            continue
        binding=bindings.get(kind+'::'+model)
        if not binding:
            results.append({'kind':kind,'status':'error','error':'Нет точного артикула'})
            continue
        if results:time.sleep(1)
        try:
            offer=fetch_product(binding['url'])
            merge_offers([offer])
            results.append({'kind':kind,'status':'ok','id':offer['id']})
            progress('Обновлено: '+offer['title'])
        except (OSError,ValueError) as error:
            results.append({'kind':kind,'status':'error','error':str(error)})
            progress('Не удалось обновить: '+kind+'. Прежняя дата сохранена.')
    write_json(ROOT/'results/selection_price_update.json',{'checked_at':now_utc().isoformat(),'results':results})
    return results


def refresh_categories(pages=3, progress=print):
    """Несколько страниц каждой группы; ограничение защищает от случайного полного обхода."""
    if type(pages) is not int or not 1 <= pages <= 5:
        raise ValueError('Допустимо от 1 до 5 страниц на категорию')
    results = []
    seen = set()
    for kind, base in CATEGORIES.items():
        for page in range(1, pages + 1):
            if results:
                time.sleep(1)
            url = base if page == 1 else base + '?page=' + str(page)
            try:
                offers = [x for x in parse_page(download(url), url) if x['kind'] == kind]
                ids = {x['id'] for x in offers}
                if not ids or ids <= seen:
                    progress(kind + ': новых товаров нет, остановка категории')
                    break
                seen.update(ids)
                merge_offers(offers)
                results.append({'url':url,'status':'ok','count':len(offers)})
                progress(kind + ', страница ' + str(page) + ': ' + str(len(offers)) + ' товаров')
            except (OSError, ValueError) as error:
                results.append({'url':url,'status':'error','error':str(error)})
                progress('Не загружено: ' + url + ': ' + str(error))
                break
    write_json(ROOT/'results/catalog_update.json', {'checked_at':now_utc().isoformat(),'results':results})
    return results


def normalized(text):
    text = text.lower().replace('ё','е')
    text = re.sub(r'(\d+)\s*(?:тб|tb)\b',lambda m:str(int(m[1])*1000)+' gb',text)
    text = re.sub(r'(\d+)\s*(?:гб|gb)\b',r'\1 gb',text)
    text = re.sub(r'(\d)(ti|super)\b',r'\1 \2',text)
    return set(re.findall(r'[a-zа-я0-9]+',text))


def matches(kind, model, offer):
    if kind!=offer['kind']:
        return False
    exact = re.search(r' \[ID (\d+)\]$',model)
    if exact:
        return str(offer.get('id')) == exact[1] and model[:exact.start()] == offer['title']
    wanted = normalized(model)
    actual = normalized(offer['title'])
    if not wanted <= actual:
        return False
    if kind=='видеокарта':
        # 3060, 3060 Ti и 3060 Super - разные модели.
        for suffix in ['ti','super']:
            if (suffix in actual)!=(suffix in wanted):
                return False
    if kind in ['озу','SSD']:
        def capacity(text):
            found = re.search(r'(\d+)\s*(GB|ГБ|TB|ТБ)\b',text,re.I)
            return (int(found[1]) * (1000 if found[2].lower() in ['tb','тб'] else 1)) if found else None
        if capacity(model)!=capacity(offer['title']):
            return False
    if kind=='озу':
        lower = (offer['title']+' '+offer['brief']).lower()
        if any(x in lower for x in ['so-dimm','sodimm','registered','rdimm','ecc']):
            return False
    return True


def candidate_offers(kind,model):
    offers = load_json(CACHE,{'offers':{}})['offers'].values()
    return sorted([x for x in offers if matches(kind,model,x)],
                  key=lambda x:x['price_kopecks'] if x['price_kopecks'] is not None else 10**15)


def bind(kind,model,offer):
    if not matches(kind,model,offer):
        raise ValueError('Название или группа товара не соответствует модели')
    data = load_json(BINDINGS,{})
    data[kind+'::'+model] = {'id':offer['id'],'url':offer['url'],
                            'title':offer['title'],'confirmed_at':now_utc().isoformat()}
    write_json(BINDINGS,data)


def quote(selection, now=None, cache=None, bindings=None):
    """Строгая котировка: без свежих данных по каждой детали полной суммы нет."""
    now = now or now_utc()
    cache = cache if cache is not None else load_json(CACHE,{'offers':{}})
    bindings = bindings if bindings is not None else load_json(BINDINGS,{})
    rows, problems, total = [],[],0
    for kind in CATEGORIES:
        model = selection.get(kind)
        if model is None:
            problems.append(kind+': компонент не выбран')
            continue
        if kind=='видеокарта' and model=='Без отдельной видеокарты':
            rows.append({'kind':kind,'model':model,'title':model,'price_kopecks':0,'source':'Отдельная карта не покупается'})
            continue
        binding = bindings.get(kind+'::'+model)
        if not binding:
            problems.append(kind+': нет привязки к конкретному товару - '+model)
            continue
        offer = cache['offers'].get(binding['id'])
        try:
            if offer is None or offer['url']!=binding['url'] or not matches(kind,model,offer):
                raise ValueError('артикул, модель или ссылка не совпадают')
            stamp = datetime.fromisoformat(offer['fetched_at'])
            if stamp.tzinfo is None or now-stamp>timedelta(hours=MAX_AGE_HOURS) or stamp-now>timedelta(minutes=5):
                raise ValueError('цена старше 24 часов или некорректно время')
            amount = offer['price_kopecks']
            if type(amount) is not int or amount<=0 or offer['currency']!='RUB':
                raise ValueError('нет положительной цены в рублях')
            if offer.get('preorder') or offer.get('hidden'):
                raise ValueError('предзаказ или скрытая карточка')
        except (ValueError,KeyError,TypeError) as error:
            problems.append(kind+': '+str(error))
            continue
        rows.append(dict(offer,model=model))
        total += amount
    return {'mode':'real','store':'Регард','rows':rows,'problems':problems,
            'total_kopecks':None if problems else total,
            'availability_note':'Цены карточек не подтверждают наличие всех деталей в одном городе.'}
