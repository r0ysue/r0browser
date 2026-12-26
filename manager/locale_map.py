"""The browser language of the country the exit address is in.

A site compares the language of the browser with the country it sees the
address from. An environment that leaves the country through a proxy in
Tokyo but answers in Chinese tells the site that something is off, so the
language of the environment follows the country of that exit address.

The table holds the language tags of every country. The tags are the ones
Chrome uses for that country, so the browser answers the way a browser of
that place answers. English is added to the list of a country whose own
language is not English, because a browser of that place usually keeps
English as a second language.
"""

# The language tags of every country, in the order a browser of that country
# sends them. The short form of a tag is added when it is not there yet.
COUNTRY_LANGUAGES = {
    'AD': ['ca-ES', 'es-ES'],
    'AE': ['ar-AE'],
    'AF': ['fa-AF', 'ps'],
    'AG': ['en-AG'],
    'AI': ['en-AI'],
    'AL': ['sq-AL'],
    'AM': ['hy-AM'],
    'AO': ['pt-AO'],
    'AQ': ['en-AQ'],
    'AR': ['es-AR'],
    'AS': ['en-AS', 'sm-AS'],
    'AT': ['de-AT'],
    'AU': ['en-AU'],
    'AW': ['nl-AW', 'en-AW'],
    'AX': ['sv-AX', 'fi-AX'],
    'AZ': ['az-AZ'],
    'BA': ['bs-BA', 'hr-BA'],
    'BB': ['en-BB'],
    'BD': ['bn-BD'],
    'BE': ['nl-BE', 'fr-BE'],
    'BF': ['fr-BF'],
    'BG': ['bg-BG'],
    'BH': ['ar-BH'],
    'BI': ['fr-BI', 'rn-BI'],
    'BJ': ['fr-BJ'],
    'BL': ['fr-BL'],
    'BM': ['en-BM'],
    'BN': ['ms-BN'],
    'BO': ['es-BO', 'qu-BO'],
    'BQ': ['nl-BQ', 'en-BQ'],
    'BR': ['pt-BR'],
    'BS': ['en-BS'],
    'BT': ['dz-BT'],
    'BW': ['en-BW'],
    'BY': ['be-BY', 'ru-BY'],
    'BZ': ['en-BZ'],
    'CA': ['en-CA', 'fr-CA'],
    'CC': ['en-CC'],
    'CD': ['fr-CD', 'ln-CD'],
    'CF': ['fr-CF', 'sg-CF'],
    'CG': ['fr-CG'],
    'CH': ['de-CH', 'fr-CH', 'it-CH'],
    'CI': ['fr-CI'],
    'CK': ['en-CK'],
    'CL': ['es-CL'],
    'CM': ['fr-CM', 'en-CM'],
    'CN': ['zh-CN'],
    'CO': ['es-CO'],
    'CR': ['es-CR'],
    'CU': ['es-CU'],
    'CV': ['pt-CV'],
    'CW': ['nl-CW', 'en-CW'],
    'CX': ['en-CX'],
    'CY': ['el-CY', 'tr-CY'],
    'CZ': ['cs-CZ'],
    'DE': ['de-DE'],
    'DJ': ['fr-DJ', 'ar-DJ'],
    'DK': ['da-DK'],
    'DM': ['en-DM'],
    'DO': ['es-DO'],
    'DZ': ['ar-DZ', 'fr-DZ'],
    'EC': ['es-EC'],
    'EE': ['et-EE'],
    'EG': ['ar-EG'],
    'EH': ['ar-EH'],
    'ER': ['ti-ER', 'ar-ER'],
    'ES': ['es-ES'],
    'ET': ['am-ET'],
    'FI': ['fi-FI', 'sv-FI'],
    'FJ': ['en-FJ', 'fj-FJ'],
    'FK': ['en-FK'],
    'FM': ['en-FM'],
    'FO': ['fo-FO'],
    'FR': ['fr-FR'],
    'GA': ['fr-GA'],
    'GB': ['en-GB'],
    'GD': ['en-GD'],
    'GE': ['ka-GE'],
    'GF': ['fr-GF'],
    'GG': ['en-GB'],
    'GH': ['en-GH'],
    'GI': ['en-GI'],
    'GL': ['kl-GL'],
    'GM': ['en-GM'],
    'GN': ['fr-GN'],
    'GP': ['fr-GP'],
    'GQ': ['es-GQ', 'fr-GQ'],
    'GR': ['el-GR'],
    'GT': ['es-GT'],
    'GU': ['en-US'],
    'GW': ['pt-GW'],
    'GY': ['en-GY'],
    'HK': ['zh-HK', 'zh-Hant-HK'],
    'HN': ['es-HN'],
    'HR': ['hr-HR'],
    'HT': ['fr-HT', 'ht-HT'],
    'HU': ['hu-HU'],
    'ID': ['id-ID'],
    'IE': ['en-IE'],
    'IL': ['he-IL', 'ru-IL'],
    'IM': ['en-GB'],
    'IN': ['hi-IN', 'en-IN'],
    'IO': ['en-IO'],
    'IQ': ['ar-IQ'],
    'IR': ['fa-IR'],
    'IS': ['is-IS'],
    'IT': ['it-IT'],
    'JE': ['en-GB'],
    'JM': ['en-JM'],
    'JO': ['ar-JO'],
    'JP': ['ja-JP'],
    'KE': ['sw-KE', 'en-KE'],
    'KG': ['ky-KG', 'ru-KG'],
    'KH': ['km-KH'],
    'KI': ['en-KI'],
    'KM': ['ar-KM', 'fr-KM'],
    'KN': ['en-KN'],
    'KP': ['ko-KP'],
    'KR': ['ko-KR'],
    'KW': ['ar-KW'],
    'KY': ['en-KY'],
    'KZ': ['kk-KZ', 'ru-KZ'],
    'LA': ['lo-LA'],
    'LB': ['ar-LB'],
    'LC': ['en-LC'],
    'LI': ['de-CH'],
    'LK': ['si-LK', 'ta-LK'],
    'LR': ['en-LR'],
    'LS': ['en-LS', 'st-LS'],
    'LT': ['lt-LT'],
    'LU': ['fr-LU', 'de-LU', 'lb-LU'],
    'LV': ['lv-LV'],
    'LY': ['ar-LY'],
    'MA': ['ar-MA', 'fr-MA'],
    'MC': ['fr-MC'],
    'MD': ['ro-MD', 'ru-MD'],
    'ME': ['sr-ME'],
    'MF': ['fr-MF'],
    'MG': ['fr-MG', 'mg-MG'],
    'MH': ['en-MH'],
    'MK': ['mk-MK'],
    'ML': ['fr-ML'],
    'MM': ['my-MM'],
    'MN': ['mn-MN'],
    'MO': ['zh-MO', 'pt-MO'],
    'MP': ['en-US'],
    'MQ': ['fr-MQ'],
    'MR': ['ar-MR'],
    'MS': ['en-MS'],
    'MT': ['mt-MT', 'en-MT'],
    'MU': ['en-MU', 'fr-MU'],
    'MV': ['dv-MV'],
    'MW': ['en-MW', 'ny-MW'],
    'MX': ['es-MX'],
    'MY': ['ms-MY'],
    'MZ': ['pt-MZ'],
    'NA': ['en-NA'],
    'NC': ['fr-NC'],
    'NE': ['fr-NE'],
    'NF': ['en-NF'],
    'NG': ['en-NG'],
    'NI': ['es-NI'],
    'NL': ['nl-NL'],
    'NO': ['nb-NO', 'no-NO'],
    'NP': ['ne-NP'],
    'NR': ['en-NR'],
    'NU': ['en-NU'],
    'NZ': ['en-NZ'],
    'OM': ['ar-OM'],
    'PA': ['es-PA'],
    'PE': ['es-PE'],
    'PF': ['fr-PF'],
    'PG': ['en-PG'],
    'PH': ['en-PH', 'fil-PH'],
    'PK': ['ur-PK', 'en-PK'],
    'PL': ['pl-PL'],
    'PM': ['fr-PM'],
    'PN': ['en-PN'],
    'PR': ['es-PR', 'en-PR'],
    'PS': ['ar-PS'],
    'PT': ['pt-PT'],
    'PW': ['en-PW'],
    'PY': ['es-PY'],
    'QA': ['ar-QA'],
    'RE': ['fr-RE'],
    'RO': ['ro-RO'],
    'RS': ['sr-RS'],
    'RU': ['ru-RU'],
    'RW': ['rw-RW', 'en-RW'],
    'SA': ['ar-SA'],
    'SB': ['en-SB'],
    'SC': ['fr-SC', 'en-SC'],
    'SD': ['ar-SD'],
    'SE': ['sv-SE'],
    'SG': ['en-SG', 'zh-SG'],
    'SH': ['en-GB'],
    'SI': ['sl-SI'],
    'SJ': ['nb-SJ', 'no-SJ'],
    'SK': ['sk-SK'],
    'SL': ['en-SL'],
    'SM': ['it-SM'],
    'SN': ['fr-SN'],
    'SO': ['so-SO', 'ar-SO'],
    'SR': ['nl-SR'],
    'SS': ['en-SS'],
    'ST': ['pt-ST'],
    'SV': ['es-SV'],
    'SX': ['nl-SX', 'en-SX'],
    'SY': ['ar-SY'],
    'SZ': ['en-SZ', 'ss-SZ'],
    'TC': ['en-TC'],
    'TD': ['fr-TD', 'ar-TD'],
    'TF': ['fr-TF'],
    'TG': ['fr-TG'],
    'TH': ['th-TH'],
    'TJ': ['tg-TJ', 'ru-TJ'],
    'TK': ['en-TK'],
    'TL': ['pt-TL'],
    'TM': ['tk-TM', 'ru-TM'],
    'TN': ['ar-TN'],
    'TO': ['to-TO', 'en-TO'],
    'TR': ['tr-TR'],
    'TT': ['en-TT'],
    'TV': ['en-TV'],
    'TW': ['zh-TW', 'zh-Hant-TW'],
    'TZ': ['sw-TZ', 'en-TZ'],
    'UA': ['uk-UA'],
    'UG': ['sw-UG', 'en-UG'],
    'US': ['en-US'],
    'UY': ['es-UY'],
    'UZ': ['uz-UZ', 'ru-UZ'],
    'VA': ['it-VA', 'la-VA'],
    'VC': ['en-VC'],
    'VE': ['es-VE'],
    'VG': ['en-VG'],
    'VI': ['en-US'],
    'VN': ['vi-VN'],
    'VU': ['bi-VU', 'en-VU'],
    'WF': ['fr-WF'],
    'WS': ['sm-WS', 'en-WS'],
    'XK': ['sq-XK', 'sr-XK'],
    'YE': ['ar-YE'],
    'YT': ['fr-YT'],
    'ZA': ['en-ZA', 'af-ZA'],
    'ZM': ['en-ZM'],
    'ZW': ['en-ZW', 'sn-ZW'],
}

# The name of a country is used when the answer of the service of the
# position carries the name but no code.
COUNTRY_NAMES = {
    'afghanistan': 'AF',
    'aland islands': 'AX',
    'albania': 'AL',
    'algeria': 'DZ',
    'american samoa': 'AS',
    'andorra': 'AD',
    'angola': 'AO',
    'antarctica': 'AQ',
    'antigua and barbuda': 'AG',
    'argentina': 'AR',
    'armenia': 'AM',
    'aruba': 'AW',
    'australia': 'AU',
    'austria': 'AT',
    'azerbaijan': 'AZ',
    'bahamas': 'BS',
    'bahrain': 'BH',
    'bangladesh': 'BD',
    'barbados': 'BB',
    'belarus': 'BY',
    'belgium': 'BE',
    'belize': 'BZ',
    'benin': 'BJ',
    'bermuda': 'BM',
    'bhutan': 'BT',
    'bolivia': 'BO',
    'bosnia and herzegovina': 'BA',
    'botswana': 'BW',
    'brazil': 'BR',
    'brunei': 'BN',
    'bulgaria': 'BG',
    'burkina faso': 'BF',
    'burundi': 'BI',
    'cambodia': 'KH',
    'cameroon': 'CM',
    'canada': 'CA',
    'cape verde': 'CV',
    'cayman islands': 'KY',
    'central african republic': 'CF',
    'chad': 'TD',
    'chile': 'CL',
    'china': 'CN',
    'colombia': 'CO',
    'comoros': 'KM',
    'congo': 'CG',
    'congo, the democratic republic of the': 'CD',
    'costa rica': 'CR',
    "cote d'ivoire": 'CI',
    'croatia': 'HR',
    'cuba': 'CU',
    'curacao': 'CW',
    'cyprus': 'CY',
    'czech republic': 'CZ',
    'czechia': 'CZ',
    'denmark': 'DK',
    'djibouti': 'DJ',
    'dominica': 'DM',
    'dominican republic': 'DO',
    'ecuador': 'EC',
    'egypt': 'EG',
    'el salvador': 'SV',
    'equatorial guinea': 'GQ',
    'eritrea': 'ER',
    'estonia': 'EE',
    'eswatini': 'SZ',
    'ethiopia': 'ET',
    'falkland islands': 'FK',
    'faroe islands': 'FO',
    'fiji': 'FJ',
    'finland': 'FI',
    'france': 'FR',
    'french guiana': 'GF',
    'french polynesia': 'PF',
    'gabon': 'GA',
    'gambia': 'GM',
    'georgia': 'GE',
    'germany': 'DE',
    'ghana': 'GH',
    'gibraltar': 'GI',
    'greece': 'GR',
    'greenland': 'GL',
    'grenada': 'GD',
    'guadeloupe': 'GP',
    'guam': 'GU',
    'guatemala': 'GT',
    'guernsey': 'GG',
    'guinea': 'GN',
    'guinea-bissau': 'GW',
    'guyana': 'GY',
    'haiti': 'HT',
    'honduras': 'HN',
    'hong kong': 'HK',
    'hungary': 'HU',
    'iceland': 'IS',
    'india': 'IN',
    'indonesia': 'ID',
    'iran': 'IR',
    'iraq': 'IQ',
    'ireland': 'IE',
    'isle of man': 'IM',
    'israel': 'IL',
    'italy': 'IT',
    'jamaica': 'JM',
    'japan': 'JP',
    'jersey': 'JE',
    'jordan': 'JO',
    'kazakhstan': 'KZ',
    'kenya': 'KE',
    'kiribati': 'KI',
    'korea, south': 'KR',
    'south korea': 'KR',
    'korea, north': 'KP',
    'north korea': 'KP',
    'kosovo': 'XK',
    'kuwait': 'KW',
    'kyrgyzstan': 'KG',
    'laos': 'LA',
    'latvia': 'LV',
    'lebanon': 'LB',
    'lesotho': 'LS',
    'liberia': 'LR',
    'libya': 'LY',
    'liechtenstein': 'LI',
    'lithuania': 'LT',
    'luxembourg': 'LU',
    'macao': 'MO',
    'macau': 'MO',
    'madagascar': 'MG',
    'malawi': 'MW',
    'malaysia': 'MY',
    'maldives': 'MV',
    'mali': 'ML',
    'malta': 'MT',
    'marshall islands': 'MH',
    'martinique': 'MQ',
    'mauritania': 'MR',
    'mauritius': 'MU',
    'mayotte': 'YT',
    'mexico': 'MX',
    'micronesia': 'FM',
    'moldova': 'MD',
    'monaco': 'MC',
    'mongolia': 'MN',
    'montenegro': 'ME',
    'morocco': 'MA',
    'mozambique': 'MZ',
    'myanmar': 'MM',
    'burma': 'MM',
    'namibia': 'NA',
    'nauru': 'NR',
    'nepal': 'NP',
    'netherlands': 'NL',
    'new caledonia': 'NC',
    'new zealand': 'NZ',
    'nicaragua': 'NI',
    'niger': 'NE',
    'nigeria': 'NG',
    'niue': 'NU',
    'norfolk island': 'NF',
    'north macedonia': 'MK',
    'norway': 'NO',
    'oman': 'OM',
    'pakistan': 'PK',
    'palau': 'PW',
    'palestine': 'PS',
    'panama': 'PA',
    'papua new guinea': 'PG',
    'paraguay': 'PY',
    'peru': 'PE',
    'philippines': 'PH',
    'pitcairn': 'PN',
    'poland': 'PL',
    'portugal': 'PT',
    'puerto rico': 'PR',
    'qatar': 'QA',
    'reunion': 'RE',
    'romania': 'RO',
    'russia': 'RU',
    'russian federation': 'RU',
    'rwanda': 'RW',
    'saint kitts and nevis': 'KN',
    'saint lucia': 'LC',
    'saint vincent and the grenadines': 'VC',
    'samoa': 'WS',
    'san marino': 'SM',
    'sao tome and principe': 'ST',
    'saudi arabia': 'SA',
    'senegal': 'SN',
    'serbia': 'RS',
    'seychelles': 'SC',
    'sierra leone': 'SL',
    'singapore': 'SG',
    'sint maarten': 'SX',
    'slovakia': 'SK',
    'slovenia': 'SI',
    'solomon islands': 'SB',
    'somalia': 'SO',
    'south africa': 'ZA',
    'south sudan': 'SS',
    'spain': 'ES',
    'sri lanka': 'LK',
    'sudan': 'SD',
    'suriname': 'SR',
    'svalbard and jan mayen': 'SJ',
    'sweden': 'SE',
    'switzerland': 'CH',
    'syria': 'SY',
    'taiwan': 'TW',
    'tajikistan': 'TJ',
    'tanzania': 'TZ',
    'thailand': 'TH',
    'timor-leste': 'TL',
    'togo': 'TG',
    'tokelau': 'TK',
    'tonga': 'TO',
    'trinidad and tobago': 'TT',
    'tunisia': 'TN',
    'turkey': 'TR',
    'turkmenistan': 'TM',
    'turks and caicos islands': 'TC',
    'tuvalu': 'TV',
    'uganda': 'UG',
    'ukraine': 'UA',
    'united arab emirates': 'AE',
    'united kingdom': 'GB',
    'united states': 'US',
    'united states of america': 'US',
    'uruguay': 'UY',
    'uzbekistan': 'UZ',
    'vanuatu': 'VU',
    'vatican': 'VA',
    'vatican city': 'VA',
    'venezuela': 'VE',
    'vietnam': 'VN',
    'viet nam': 'VN',
    'western sahara': 'EH',
    'yemen': 'YE',
    'zambia': 'ZM',
    'zimbabwe': 'ZW',
}

# The language of a country that is not in the table. English is the language
# that is spoken in the most places, so it is the one that tells the least
# about where the browser is.
FALLBACK_LANGUAGES = ['en-US']


def country_code(code='', name=''):
    """Read the country of a position as the two letters of its code.

    The answer of the service of the position carries the code and the name.
    The name is used when the code is missing, because a position without a
    code still knows its country.
    """
    text = str(code or '').strip().upper()
    if len(text) == 2 and text.isalpha():
        return text
    key = str(name or '').strip().lower()
    return COUNTRY_NAMES.get(key, '')


def language_for_country(code='', name=''):
    """The language of the browser of a country, as the browser sends it.

    The answer is empty when the country is unknown, because a language that
    is made up would tell a site something that is not true.
    """
    code = country_code(code, name)
    if not code:
        return ''
    locales = COUNTRY_LANGUAGES.get(code)
    if not locales:
        locales = FALLBACK_LANGUAGES
    languages = []
    for locale in locales:
        if locale not in languages:
            languages.append(locale)
        short = locale.split('-')[0]
        if short != locale and short not in languages:
            languages.append(short)
    if not any(str(locale).lower().startswith('en') for locale in locales):
        # A browser of that place usually keeps English as a second language.
        for fallback in ('en-US', 'en'):
            if fallback not in languages:
                languages.append(fallback)
    return ','.join(languages)


# Paired macOS display suffixes from voice-pool-macos.json. Native names and
# unrelated parentheses (including the Windows and Google voices) stay intact.
MACOS_VOICE_LABELS = {
    'de-de': (' (德语（德国）)', ' (German (Germany))'),
    'en-gb': (' (英语（英国）)', ' (English (United Kingdom))'),
    'en-us': (' (英语（美国）)', ' (English (United States))'),
    'es-es': (' (西班牙语（西班牙）)', ' (Spanish (Spain))'),
    'es-mx': (' (西班牙语（墨西哥）)', ' (Spanish (Mexico))'),
    'fi-fi': (' (芬兰语（芬兰）)', ' (Finnish (Finland))'),
    'fr-ca': (' (法语（加拿大）)', ' (French (Canada))'),
    'fr-fr': (' (法语（法国）)', ' (French (France))'),
    'it-it': (' (意大利语（意大利）)', ' (Italian (Italy))'),
    'ja-jp': (' (日语（日本）)', ' (Japanese (Japan))'),
    'ko-kr': (' (韩语（韩国）)', ' (Korean (South Korea))'),
    'pt-br': (' (葡萄牙语（巴西）)', ' (Portuguese (Brazil))'),
    'zh-cn': (' (中文（中国大陆）)', ' (Chinese (China mainland))'),
    'zh-tw': (' (中文（台湾）)', ' (Chinese (Taiwan))'),
}


def _english_voice_names(fingerprint, items):
    platform = fingerprint.get('platform_fp')
    if isinstance(platform, dict) and platform.get('platform') not in (None, '', 'MacIntel'):
        return
    seen = {}
    result = []
    for voice in items:
        if not isinstance(voice, dict):
            result.append(voice)
            continue
        lang = str(voice.get('lang') or '').strip().lower()
        labels = MACOS_VOICE_LABELS.get(lang)
        name = voice.get('name')
        if not labels or not isinstance(name, str) or not name.endswith(labels):
            result.append(voice)
            continue
        chinese, english = labels
        if name.endswith(chinese):
            name = name[: -len(chinese)] + english
            voice['name'] = name
        key = (name, lang)
        if key in seen:
            if voice.get('default') is True:
                seen[key]['default'] = True
            continue
        seen[key] = voice
        result.append(voice)
    items[:] = result


def align_voice_language(fingerprint, languages):
    """Localize the launch copy and apply the existing default selection for explicit languages."""
    voices = fingerprint.get('voices_fp')
    if not isinstance(voices, dict):
        return
    items = voices.get('voices')
    if not isinstance(items, list) or not items:
        return
    wanted = [value.strip().lower() for value in languages if value.strip()]
    module = fingerprint.get('language_fp')
    saved = module.get('languages') if isinstance(module, dict) else None
    primary = (
        wanted[0]
        if wanted
        else (str(saved[0]).strip().lower() if isinstance(saved, list) and saved else '')
    )
    if primary.split('-')[0] == 'en':
        _english_voice_names(fingerprint, items)
    # Without a launch override the snapshot keeps its own default.
    if not wanted:
        return
    chosen = None
    for voice in items:
        if isinstance(voice, dict) and str(voice.get('lang') or '').strip().lower() == wanted[0]:
            chosen = voice
            break
    if chosen is None:
        for voice in items:
            if not isinstance(voice, dict):
                continue
            lang = str(voice.get('lang') or '').strip().lower()
            if lang and any(lang == value.split('-')[0] for value in wanted):
                chosen = voice
                break
    if chosen is None:
        return
    for voice in items:
        if isinstance(voice, dict):
            voice['default'] = voice is chosen
