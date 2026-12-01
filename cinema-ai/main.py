import asyncio
import json
import logging
import re
import unicodedata
from collections import defaultdict, OrderedDict
from contextlib import asynccontextmanager
from datetime import date, timedelta
from math import isfinite
from time import monotonic, perf_counter
from typing import Annotated, Callable, Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints

@asynccontextmanager
async def lifespan(app: FastAPI):
    async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
        app.state.http_client = client
        app.state.tmdb_cache = OrderedDict()
        yield


app = FastAPI(title="LABTV Cinema", lifespan=lifespan)
TMDB = "http://127.0.0.1:8001/tmdb"
DAILY_GENRE = "http://127.0.0.1:8001/cinema/daily-genre"
OLLAMA = "http://127.0.0.1:11434/api/chat"
OLLAMA_EMBED = "http://127.0.0.1:11434/api/embed"
EMBED_MODEL = "nomic-embed-text:latest"
MODEL = "qwen2.5:0.5b"
logger = logging.getLogger("uvicorn.error")
GENRES = {
    "Azione": (28, r"azion[ei]|action"),
    "Avventura": (12, r"avventur[ae]"),
    "Animazione": (16, r"animazion[ei]|cartoni"),
    "Commedia": (35, r"commedi[ae]|divertent[ei]|ridere"),
    "Dramma": (18, r"dramm[ai]|drammatic[oi]"),
    "Fantascienza": (878, r"fantascienza|sci-fi"),
    "Fantasy": (14, r"fantasy"),
    "Horror": (27, r"horror|paura"),
    "Giallo": (9648, r"giall[oi]|mister[oi]"),
    "Romantico": (10749, r"romantic[oihae]+|romance"),
    "Thriller": (53, r"thriller|suspense|psicologic[oihe]+"),
    "Documentario": (99, r"documentar[io]+"),
}
THEMES = {
    "Natale": (("christmas",), r"natal[ei]|natalizi[oaeh]+|babbo natale|vigilia di natale"),
    "Halloween": (("halloween",), r"halloween|notte delle streghe"),
    "guerra": (("war", "wartime"), r"guerra|bellic[oihe]+|conflitto armato"),
    "magia": (("magic",), r"magi[ae]|magic[oihe]+|incantesim[oi]|stregoneria"),
    "sport": (("sports", "sport"), r"sport(?:iv[oihe]+)?|agonismo"),
    "spazio": (("outer space", "space travel"), r"spazio|spazial[ei]|astronaut[ai]|orbita"),
    "montagna": (("mountain", "mountaineering"), r"montagn[ae]|alp[ei]|alpinismo|alta quota"),
    "mare": (("ocean", "sea"), r"mar[ei]|ocean[oi]|in acqua|in barca"),
    "thriller psicologico": (("psychological thriller",), r"thriller psicologic[oi]|thriller psychological"),
    "viaggi nel tempo": (("time travel",), r"viagg[io] nel tempo"),
    "storia vera": (("based on true story",), r"stor(?:ia|ie) ver[ae]|fatt[oi] real[ei]"),
    "intelligenza artificiale": (("artificial intelligence",), r"intelligenza artificiale"),
    "seconda guerra mondiale": (("world war ii",), r"seconda guerra mondiale|2ª guerra mondiale"),
    "prima guerra mondiale": (("world war i",), r"prima guerra mondiale|1ª guerra mondiale"),
    "Medioevo": (("medieval", "middle ages"), r"medioevo|medieval[ei]"),
    "antica Roma": (("ancient rome",), r"antic[ao] roma|impero romano"),
    "epoca vittoriana": (("victorian england", "victorian era"), r"epoca vittoriana|età vittoriana|era vittoriana"),
    "primo contatto": (("first contact", "alien contact"),
                      r"prim[oi] contatt[oi]|incontro con (?:gli )?alien[oi]|"
                      r"(?:comunica|dialoga|decifra|linguagg)\w*.{0,60}(?:alien|extraterrestr)\w*"),
    "lutto": (("grief", "loss of loved one"), r"lutt[oi]|perdita (?:di|della|del)|"
              r"(?:morte|muore|perso)\b.{0,40}\b(?:figli[oa]|gemell[oa]|famigliar[ei]|madre|padre)"),
    "solitudine": (("loneliness", "social isolation"), r"solitudin[ei]|isolamento sociale|solitar[ioae]+"),
    "amicizia improbabile": (("unlikely friendship", "unlikely friends"),
                             r"amicizi[ae] (?:improbabil[ei]|inaspettat[ae]|insolit[ae])"),
    "soprannaturale": (("supernatural",), r"soprannatural[ei]|paranormal[ei]"),
}
DIRECTOR = re.compile(r"\b(?:regia di|regia\s*:|regista\s*:|dirett[oaie]\s+da|girat[oaie]\s+da)\s*(.+)", re.I)
CAST = re.compile(r"\b(?:con\b|interpretat[oaie]\s+da\b|attor[ei]\s*:)\s*(.+)", re.I)
BY_PERSON = re.compile(r"\b(?:film|opere|cinema)\s+di\s+(.+)", re.I)
FOLLOW_UP = re.compile(
    r"^(?:e\s+|qualcosa\s+(?:di\s+)?(?:più|meno|sotto)|(?:più|meno|sotto|invece|ancora|altri|altre)\b)|"
    r"\b(?:dello stesso tipo|della stessa epoca|di questi|come quelli|come quelli di prima)\b", re.I
)
NEGATION = re.compile(
    r"\b(?:senza|niente|evita|escludi|non voglio|non cerco|non sia|non siano)\s+"
    r"([^,;.!?]*?)(?=[,;.!?]|\b(?:ma|però|invece|uscit[oaie]|dirett[oaie]|regia di|"
    r"(?:prima del|dopo il|del|dal|nel|tra|fra)(?:\s+il)?\s+(?:19|20)\d{2})\b|$)", re.I
)
MAX_RESULTS = 10
NUMBER_WORDS = dict(zip(
    "un uno una due tre quattro cinque sei sette otto nove dieci undici dodici tredici quattordici "
    "quindici sedici diciassette diciotto diciannove venti trenta quaranta cinquanta sessanta "
    "settanta ottanta novanta cento decina dozzina".split(),
    [1, 1, 1, *range(2, 21), *range(30, 100, 10), 100, 10, 12],
))
for stem, tens in zip(("venti", "trenta", "quaranta", "cinquanta", "sessanta", "settanta", "ottanta", "novanta"),
                       range(20, 100, 10)):
    for unit, number in zip(("uno", "due", "tre", "quattro", "cinque", "sei", "sette", "otto", "nove"), range(1, 10)):
        NUMBER_WORDS[(stem[:-1] if number in {1, 8} else stem) + unit] = tens + number
    NUMBER_WORDS[stem + "tré"] = tens + 3
NUMBER_WORDS["zero"] = 0
QUANTITY_TOKEN = rf"(?:\d{{1,3}}|{'|'.join(sorted(NUMBER_WORDS, key=len, reverse=True))})"
QUANTITY = re.compile(
    rf"\b(?:una\s+)?({QUANTITY_TOKEN})\s+"
    r"(?:(?:altr[ei]|di|bel|bell[ei]|ottim[ei]|grand[ei]|valid[ei]|divers[ei]|recent[ei]|nuov[ei])\s+){0,3}"
    r"(?:film|pellicol[ae]|titol[oi]|consigli|suggerimenti|risultati|thriller|giall[oi]|commedi[ae]|"
    r"documentar[io]+|drammi|horror|romantic[oihe]+|fantasy|western)\b",
    re.I,
)
QUANTITY_ALONE = re.compile(
    rf"^(?:(?:puoi\s+)?(?:mi\s+|(?:me\s+)?ne\s+)?(?:voglio|vorrei|dai|dammi|dammene|mostrami|mostramene|"
    rf"consigli(?:a|ami|armi)?|suggerisci(?:mi)?|suggerirmi|proponi(?:mi)?|propormi|indicami|darmi|mostrarmi)\s+)?"
    rf"(?:altr[ei]\s+)?(?:una\s+)?({QUANTITY_TOKEN})(?:\s+per favore)?[.!?]*$",
    re.I,
)
QUANTITY_BEFORE_LIST = re.compile(rf"\b({QUANTITY_TOKEN})\s*:\s*\S", re.I)
Greeting = re.compile(r"(?:ciao|salve|buongiorno|buonasera|grazie|come va|come stai|cosa sai fare)[!.? ]*", re.I)
TitlePattern = re.compile(
    r'["“«]([^"”»]{2,100})["”»]|\b(?:simil[ei]\s+(?:a|ad)|come|alla maniera di|parlami di)\s+([^,;?!\n]{2,100})',
    re.I,
)
PSYCHOLOGICAL = re.compile(r"psicologic|psychological", re.I)
PSYCHOLOGICAL_CUES = {
    "identità e memoria": r"identit[àa]|memoria|amnesia|ricordi|passato rimosso",
    "realtà e percezione": r"realt[àa]|allucinazion|visione|immaginari|delirio|paranoia|incubo|sogno",
    "tensione mentale": r"ossession|mentale|psichiat|manicom|trauma|psicolog|manipolazion|doppia personalit",
    "indagine e mistero": r"scompars|indag|mister|detective|investig|sospett|segreto",
}
PSYCHOLOGICAL_KEYWORDS = {
    "psychological thriller", "unreliable narrator", "repressed memory",
    "alternate reality", "identity crisis", "amnesia", "paranoia", "mental illness",
    "psychiatric hospital", "mental institution", "mental asylum", "hallucination",
    "dissociative identity disorder", "plot twist",
}
REFERENCE_MOTIFS = (
    (r"fantasm|paranormal|soprannatural|vedere (?:la gente|i) mort[ai]|spiriti dei morti",
     {"ghost", "ghost child", "afterlife", "paranormal phenomena", "supernatural thriller",
      "supernatural horror", "spiritism"}),
    (r"viagg[io] nel tempo|macchina del tempo", {"time travel", "time machine", "time loop"}),
    (r"prim[oi] contatt[oi]|comunica\w*.{0,40}extraterrestr", {"first contact", "alien contact"}),
)
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Genre = Annotated[str, StringConstraints(max_length=30)]


class ChatRequest(BaseModel):
    message: ShortText
    genres: list[Genre] = Field(default_factory=list, max_length=4)
    context: list[ShortText] = Field(default_factory=list, max_length=3)
    quick_genre: Genre | None = None


class Movie(BaseModel):
    id: int
    title: str
    poster_path: str | None = None
    release_date: str = ""
    overview: str = ""
    reason: str = ""


class CandidateSet(BaseModel):
    movies: list[Movie]
    reference: str | None = None
    reference_overview: str = ""
    excluded_genres: list[str] = Field(default_factory=list)
    themes: list[str] = Field(default_factory=list)


class ChatResponse(BaseModel):
    message: str
    movies: list[Movie]
    mode: Literal["ai", "catalog", "help"]



async def http_client(request: Request):
    client = getattr(request.app.state, "http_client", None)
    if client is not None:
        yield client
    else:
        async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
            yield client


ServiceClient = Annotated[httpx.AsyncClient, Depends(http_client)]


@app.get("/health")
def health():
    return {"status": "ok"}


def request_filters(text: str) -> dict[str, str]:
    filters = {}
    runtime = re.search(r"(?:sotto|meno di|massimo|entro)\s+(\d{2,3})\s+minut", text, re.I)
    if runtime:
        filters["with_runtime.lte"] = runtime[1]
    decades = {"venti": 20, "trenta": 30, "quaranta": 40, "cinquanta": 50,
               "sessanta": 60, "settanta": 70, "ottanta": 80, "novanta": 90}
    decade = re.search(rf"\banni\s+['’]?(\d{{2}}|\d{{4}}|{'|'.join(decades)})\b", text, re.I)
    if decade:
        year = int(decade[1]) if decade[1].isdigit() else decades[decade[1].casefold()]
        if year < 100:
            year += 1900 if year >= 20 else 2000
        if 1900 <= year <= 2090:
            filters["primary_release_date.gte"] = f"{year}-01-01"
            filters["primary_release_date.lte"] = f"{year + 9}-12-31"
    # A date in the setting or in a quoted reference is not a release-date filter.
    release_text = re.sub(r"\bambientat[oaie]\s+(?:nel|negli anni|tra il|tra|dal)\s+"
                          r"(?:['’]?\d{2,4})(?:\s+(?:e|al)\s+(?:il\s+)?\d{4})?", "", text, flags=re.I)
    years = re.search(r"\b(?:(?:tra|fra|dal)\s+(?:il\s+)?)?((?:19|20)\d{2})"
                      r"(?:\s*(?:-|–)\s*|\s+(?:e|al)\s+(?:il\s+)?)((?:19|20)\d{2})\b",
                      release_text, re.I)
    single = re.search(r"\b(del|nel|dell’anno|dell'anno|dal|dopo il|prima del|entro il|fino al)\s+"
                       r"((?:19|20)\d{2})\b", release_text, re.I)
    if years:
        filters["primary_release_date.gte"] = f"{years[1]}-01-01"
        filters["primary_release_date.lte"] = f"{years[2]}-12-31"
    elif single:
        phrase, year = single[1].casefold(), int(single[2])
        if phrase not in {"prima del", "entro il", "fino al"}:
            filters["primary_release_date.gte"] = f"{year + (phrase == 'dopo il')}-01-01"
        if phrase not in {"dal", "dopo il"}:
            filters["primary_release_date.lte"] = f"{year - (phrase == 'prima del')}-12-31"
    else:
        bare = re.search(r"(?:^|\b(?:film|thriller|giall[oi]|commedi[ae]|fantascienza|documentar[io]+)\s+)"
                         r"((?:19|20)\d{2})[.!?\s]*$", release_text, re.I)
        if bare:
            filters["primary_release_date.gte"] = f"{bare[1]}-01-01"
            filters["primary_release_date.lte"] = f"{bare[1]}-12-31"
    if re.search(r"\b(?:film italian[oi]|cinema italiano|produzione italiana|commedi[ae] italian[ae])\b", text, re.I):
        filters["with_original_language"] = "it"
    recent = re.search(rf"\bultim[io]\s+({QUANTITY_TOKEN})\s+anni\b", text, re.I)
    if not any(key.startswith("primary_release_date") for key in filters) and (
        recent or re.search(r"\b(?:recent[ei]|ultime uscite|nuove uscite)\b", text, re.I)
    ):
        token = recent[1].casefold() if recent else "due"
        span = int(token) if token.isdigit() else NUMBER_WORDS[token]
        today = date.today()
        year = today.year - max(1, span)
        try:
            since = today.replace(year=max(1900, year))
        except ValueError:
            since = (today - timedelta(days=1)).replace(year=max(1900, year))
        filters["primary_release_date.gte"] = since.isoformat()
    return filters


def requested_count(text: str) -> int:
    match = QUANTITY.search(text) or QUANTITY_ALONE.fullmatch(text.strip()) or QUANTITY_BEFORE_LIST.search(text)
    if not match:
        return 3
    token = match[1].casefold()
    number = int(token) if token.isdigit() else NUMBER_WORDS[token]
    return number


def previous_request(request: ChatRequest) -> str:
    if not request.context or TitlePattern.search(request.message):
        return ""
    if FOLLOW_UP.search(request.message) or QUANTITY_ALONE.fullmatch(request.message):
        relevant = []
        for turn in reversed(request.context):
            relevant.append(turn)
            if not (FOLLOW_UP.search(turn) or QUANTITY_ALONE.fullmatch(turn)):
                break
        return " ".join(reversed(relevant))
    return ""


async def tmdb_data(client: httpx.AsyncClient, endpoint: str, params: dict | None = None) -> dict:
    cache = app.state.tmdb_cache if getattr(app.state, "http_client", None) is client else None
    key = (endpoint, tuple(sorted((params or {}).items())))
    if cache is not None:
        cached = cache.get(key)
        if cached and cached[0] > monotonic():
            cache.move_to_end(key)
            return cached[1]
    started = perf_counter()
    response = await client.get(
        TMDB + endpoint, params={"language": "it-IT", "include_adult": "false", **(params or {})},
    )
    logger.info("cinema timing path=tmdb endpoint=%s elapsed_ms=%.1f",
                endpoint, (perf_counter() - started) * 1000)
    response.raise_for_status()
    data = response.json()
    if cache is not None:
        cache[key] = (monotonic() + 90, data)
        cache.move_to_end(key)
        if len(cache) > 128:
            cache.popitem(last=False)
    return data


async def tmdb_movies(client: httpx.AsyncClient, endpoint: str, params: dict | None = None) -> list[dict]:
    return (await tmdb_data(client, endpoint, params))["results"]


def recent_periods(today: date) -> list[dict[str, str]]:
    year = today.year
    return [
        {"primary_release_date.gte": f"{year - 1}-01-01", "primary_release_date.lte": today.isoformat()},
        {"primary_release_date.gte": f"{year - 2}-01-01", "primary_release_date.lte": f"{year - 2}-12-31"},
        {"primary_release_date.lte": f"{year - 3}-12-31"},
    ]


def released_between(movie: dict, filters: dict) -> bool:
    released = movie.get("release_date") or ""
    return bool(released and filters.get("primary_release_date.gte", "") <= released <=
                filters["primary_release_date.lte"])


async def discover_movies(client: httpx.AsyncClient, filters: dict, *, prioritize_recent: bool,
                          genre_id: int | None = None, excluded_id: int | None = None,
                          credited_ids: set[int] | None = None,
                          required_genres: frozenset[int] = frozenset(),
                          excluded_genres: frozenset[int] = frozenset(), minimum: int = 3,
                          plot_matches: Callable[[dict], bool] | None = None) -> list[dict]:
    periods = recent_periods(date.today()) if prioritize_recent else [{}]
    movies = {}
    for period in periods:
        window = {**filters, **period}
        for page in (1, 2):
            params = window if page == 1 else {**window, "page": str(page)}
            data = await tmdb_data(client, "/discover/movie", params)
            for movie in data["results"]:
                movie_id = movie.get("id")
                genres = set(movie.get("genre_ids") or [])
                if (movie_id and movie_id != excluded_id and not movie.get("adult") and movie.get("title")
                        and movie.get("overview") and released_between(movie, window)
                        and (credited_ids is None or movie_id in credited_ids)
                        and not genres.intersection(excluded_genres)
                        and required_genres.issubset(genres)
                        and (genre_id is None or genre_id in genres)
                        and (plot_matches is None or plot_matches(movie))):
                    movies[movie_id] = movie
            if len(movies) >= minimum or (data.get("total_pages") or 1) <= page:
                break
        if len(movies) >= minimum:
            break
    return list(movies.values())


def genre_names(text: str) -> list[str]:
    return [name for name, (_, pattern) in GENRES.items() if re.search(rf"\b(?:{pattern})\b", text, re.I)]

def thematic_matches(text: str) -> list[str]:
    names = [name for name, (_, pattern) in THEMES.items() if re.search(rf"\b(?:{pattern})\b", text, re.I)]
    if any(name.endswith("guerra mondiale") for name in names):
        names.remove("guerra")
    return names


async def resolve_theme(client: httpx.AsyncClient, name: str, *, combine_aliases: bool = False) -> str | None:
    async def lookup(query: str) -> str | None:
        keywords = await tmdb_movies(client, "/search/keyword", {"query": query})
        match = next((item for item in keywords if item["name"].casefold() == query), None)
        return str(match["id"]) if match else None

    alternatives = THEMES[name][0]
    if combine_aliases and len(alternatives) > 1:
        found = await asyncio.gather(*(lookup(query) for query in alternatives))
        return "|".join(dict.fromkeys(item for item in found if item)) or None
    for query in alternatives:
        found = await lookup(query)
        if found:
            return found
    return None


def comparable_title(title: str) -> str:
    normalized = unicodedata.normalize("NFKD", title.casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in normalized if not unicodedata.combining(c))))


def person_queries(text: str, *, allow_bare: bool = True) -> list[tuple[str, str]]:
    queries = []
    for role, pattern in (("director", DIRECTOR), ("cast", CAST), ("auto", BY_PERSON)):
        if role == "auto" and (queries or not allow_bare):
            continue
        match = pattern.search(text)
        if not match:
            continue
        name = re.split(r"[,;?!]|\s+(?:(?:prima del|dopo il|entro il|del|dal|nel|tra)\s+\d{4}|(?:degli|negli)\s+anni|"
                        r"uscit[oaie]|ambientat[oaie]|(?:e\s+)?(?:con|dirett[oaie]\s+da|regia di|"
                        r"interpretat[oaie]\s+da)|per favore)\b",
                        match[1], maxsplit=1, flags=re.I)[0].strip(' .:"«»“”')
        if (2 <= len(name.split()) <= 5 and not thematic_matches(name) and
                (role != "auto" or not genre_names(name)) and
                not re.match(r"^(?:un[ao]?|il|la|i|gli|le)\s", name, re.I)):
            queries.append((name, role))
    if queries or not allow_bare:
        return queries
    bare = text.strip(' .!?')
    if (re.fullmatch(r"(?:[^\W\d_][\w’'-]+\s+){1,3}[^\W\d_][\w’'-]+", bare)
            and bare[0].isupper()
            and all(word[0].isupper() or word.casefold() in {"de", "del", "da", "van", "von"} for word in bare.split())
            and not thematic_matches(bare)):
        return [(bare, "auto")]
    return []


async def person_credits(client: httpx.AsyncClient, query: tuple[str, str] | None):
    if query is None:
        return None
    name, role = query
    key = comparable_title(name)
    matches = await tmdb_movies(client, "/search/person", {"query": name})
    match = next((item for item in matches if key in {
        comparable_title(item.get("name") or ""), comparable_title(item.get("original_name") or "")
    }), None)
    if match is None:
        return None
    if role == "auto":
        role = "director" if match.get("known_for_department") == "Directing" else "cast"
    credits = await tmdb_data(client, f"/person/{match['id']}/movie_credits")
    rows = credits["cast"] if role == "cast" else [row for row in credits["crew"] if row.get("job") == "Director"]
    return match, role, {row["id"] for row in rows}


async def find_reference(client: httpx.AsyncClient, message: str) -> dict | None:
    match = TitlePattern.search(message)
    if not match:
        return None
    query = (match[1] or match[2]).strip(" .:?!")
    query = re.split(r"\s+(?:ma|però|senza|degli anni|uscit[oaie]|ambientat[oaie]|con una|che sia|del \d{4}|dal \d{4}|"
                     r"dirett[oaie] da|regia di|interpretat[oaie] da|con (?=[A-Z]\w+\s+[A-Z]))\b",
                     query, maxsplit=1, flags=re.I)[0]
    year = re.search(r"\s*\((\d{4})\)$", query)
    if year:
        query = query[:year.start()].rstrip()
    elif re.search(r"\.\s+", query):
        query = re.split(r"\.\s+", query, maxsplit=1)[0]
    if not query:
        return None
    key = comparable_title(query)
    matches = await tmdb_movies(client, "/search/movie", {"query": query})
    choices = [movie for movie in matches if not year or movie.get("release_date", "").startswith(year[1])]
    exact = next((movie for movie in choices if any(
        key == comparable_title(movie.get(field) or "") for field in ("title", "original_title")
    )), None)
    if exact or len(key) < 6:
        return exact
    return next((movie for movie in choices if any(
        key == comparable_title(part) for part in re.split(r"\s+[-–—]\s+|:\s+", movie.get("title") or "")
    )), None)


def psychological_cues(movie: dict) -> list[str]:
    overview = movie.get("overview") or ""
    return [label for label, pattern in PSYCHOLOGICAL_CUES.items()
            if re.search(rf"\b(?:{pattern})", overview, re.I)]


async def optional_tmdb(call, default):
    try:
        return await call
    except (httpx.HTTPError, KeyError, ValueError):
        return default


async def inferred_keyword_ids(client: httpx.AsyncClient, text: str) -> list[str]:
    response = await client.post(OLLAMA, timeout=httpx.Timeout(7, connect=1.5), json={
        "model": MODEL, "keep_alive": "15m", "stream": False,
        "format": {"type": "object", "properties": {"keywords": {
            "type": "array", "maxItems": 2, "items": {"type": "string"}
        }}, "required": ["keywords"]},
        "options": {"temperature": 0, "num_predict": 40},
        "messages": [
            {"role": "system", "content": "Extract up to two short English TMDB plot keywords for the core "
             "themes of the Italian film request. Ignore genres, years, names and exclusions. JSON: keywords."},
            {"role": "user", "content": text},
        ],
    })
    response.raise_for_status()
    terms = json.loads(response.json()["message"]["content"])["keywords"]
    if not isinstance(terms, list):
        return []

    async def verified(term: str) -> str | None:
        matches = await tmdb_movies(client, "/search/keyword", {"query": term})
        return next((str(item["id"]) for item in matches if item["name"].casefold() == term), None)

    clean = list(dict.fromkeys(term.strip().casefold() for term in terms
                               if isinstance(term, str) and re.fullmatch(r"[a-zA-Z -]{3,40}", term.strip())))
    found = await asyncio.gather(*(verified(term) for term in clean[:2]))
    return [item for item in found if item]


async def discover_intent(client: httpx.AsyncClient, text: str, filters: dict, prioritize_recent: bool,
                          required_genres: frozenset[int], excluded_genres: frozenset[int], limit: int) -> list[dict]:
    keywords = await inferred_keyword_ids(client, text)
    if not keywords:
        return []
    logger.info("cinema intent model=%s verified_keyword_ids=%s", MODEL, keywords)
    return await discover_movies(client, {**filters, "with_keywords": "|".join(keywords), "vote_count.gte": "0"},
                                 prioritize_recent=prioritize_recent, required_genres=required_genres,
                                 excluded_genres=excluded_genres, minimum=limit)


async def candidates(client: httpx.AsyncClient, request: ChatRequest, limit: int = 3) -> CandidateSet:
    previous_text = previous_request(request)
    text = f"{previous_text} {request.message}"
    positive = NEGATION.sub(" ", request.message)
    negative = " ".join(NEGATION.findall(request.message))
    inferred = genre_names(positive)
    previous = genre_names(previous_text)
    excluded_names = genre_names(negative)
    excluded_genres = frozenset(GENRES[name][0] for name in excluded_names)
    excluded_themes = thematic_matches(negative)
    reference_query = TitlePattern.search(request.message)
    named_people = person_queries(positive, allow_bare=not reference_query)
    if previous_text and not named_people:
        named_people = person_queries(previous_text, allow_bare=not TitlePattern.search(previous_text))
    themes = [name for name in (thematic_matches(positive) or thematic_matches(previous_text))
              if name not in excluded_themes]
    psychological = bool(PSYCHOLOGICAL.search(positive if inferred else f"{previous_text} {positive}"))
    lookup_themes = [name for name in themes if not (name == "thriller psicologico" and reference_query)]
    explicit = inferred or previous
    genres = [GENRES[name][0] for name in dict.fromkeys(explicit)
              if name in GENRES and name not in excluded_names]
    genre_text = positive if inferred else previous_text
    required_genres = (frozenset(genres) if len(genres) > 1
                       and not re.search(r"\b(?:oppure|o)\b", genre_text, re.I) else frozenset())
    reference, people_results, keywords = await asyncio.gather(
        find_reference(client, request.message),
        asyncio.gather(*(person_credits(client, entry) for entry in named_people)),
        asyncio.gather(*(resolve_theme(client, name, combine_aliases=len(lookup_themes) == 1)
                         for name in lookup_themes)),
    )
    if reference_query and not reference:
        return CandidateSet(movies=[])
    if named_people and any(entry is None for entry in people_results):
        return CandidateSet(movies=[])
    credited = [entry for entry in people_results if entry is not None]
    if not reference and not TitlePattern.search(request.message):
        reference = await find_reference(client, previous_text)
    today = date.today()
    current_filters = request_filters(positive)
    history_filters = request_filters(previous_text)
    if any(key.startswith("primary_release_date") for key in current_filters):
        history_filters = {key: value for key, value in history_filters.items()
                           if not key.startswith("primary_release_date")}
    filters = history_filters | current_filters
    prioritize_recent = not any(key.startswith("primary_release_date") for key in filters)
    filters["primary_release_date.lte"] = min(filters.get("primary_release_date.lte", today.isoformat()),
                                               today.isoformat())
    recent = bool(re.search(r"\b(?:recent[ei]|ultime uscite|nuove uscite|ultim[io]\s+\d{1,2}\s+anni)\b", text, re.I))
    filters["sort_by"] = "primary_release_date.desc" if recent else "vote_average.desc"
    filters["vote_count.gte"] = "20" if recent else "200"
    if genres:
        filters["with_genres"] = ("," if required_genres else "|").join(map(str, genres))
    credited_ids = None
    for person, role, ids in credited:
        credited_ids = ids if credited_ids is None else credited_ids & ids
        key = "with_cast" if role == "cast" else "with_crew"
        filters[key] = ",".join(filter(None, [filters.get(key), str(person["id"])]))
        filters["vote_count.gte"] = "0"
    if not credited and lookup_themes:
        filters["vote_count.gte"] = "20"
    if filters.get("primary_release_date.gte", "") > filters["primary_release_date.lte"] or credited_ids == set():
        return CandidateSet(movies=[])

    sources = []
    psychological_keyword = ""
    similarity_terms = []
    motif_ids = set()
    if reference:
        path = f"/movie/{reference['id']}"
        related, similar, reference_keywords = await asyncio.gather(
            optional_tmdb(tmdb_movies(client, path + "/recommendations"), []),
            optional_tmdb(tmdb_movies(client, path + "/similar"), []),
            optional_tmdb(tmdb_data(client, path + "/keywords"), {}),
        )
        sources.extend([(related, 4, "raccomandazioni TMDB"), (similar, 2, "film simili TMDB")])
        keyword_ids = [str(item["id"]) for item in reference_keywords.get("keywords", [])
                       if item.get("name") in PSYCHOLOGICAL_KEYWORDS]
        psychological_keyword = next((str(item["id"]) for item in reference_keywords.get("keywords", [])
                                      if item.get("name") == "psychological thriller"), "")
        reference_plot = reference.get("overview") or ""
        motif_names = set().union(*(names for pattern, names in REFERENCE_MOTIFS
                                    if re.search(pattern, reference_plot, re.I)
                                    and not re.search(pattern, negative, re.I)))
        motif_ids = {str(item["id"]) for item in reference_keywords.get("keywords", [])
                     if item.get("name") in motif_names}
        if psychological and keyword_ids:
            filters["with_keywords"] = "|".join(keyword_ids[:12])
        else:
            similarity_terms = [str(item["id"]) for item in reference_keywords.get("keywords", [])
                                if item.get("name") not in {"based on novel or book", "sequel", "revenge",
                                                            "murder", "friendship", "independent film"}][:10]
            if similarity_terms:
                filters["with_keywords"] = "|".join(sorted(motif_ids) if motif_ids else similarity_terms)
            if not genres and reference.get("genre_ids"):
                filters["with_genres"] = ",".join(map(str, reference["genre_ids"][:2]))
    if any(keywords):
        filters["with_keywords"] = ",".join(dict.fromkeys(keyword for keyword in keywords if keyword))
    missing = {name for name, keyword in zip(lookup_themes, keywords) if not keyword}

    def plot_matches(movie: dict) -> bool:
        if not missing and not excluded_themes:
            return True
        synopsis = set(thematic_matches(movie.get("overview") or ""))
        return missing.issubset(synopsis) and not synopsis.intersection(excluded_themes)

    excluded = reference["id"] if reference else None
    required_genre = genres[0] if len(genres) == 1 else None
    discover = discover_movies(client, filters, prioritize_recent=prioritize_recent,
                               genre_id=required_genre, excluded_id=excluded, credited_ids=credited_ids,
                               required_genres=required_genres, excluded_genres=excluded_genres, minimum=limit,
                               plot_matches=plot_matches)
    open_intent = not themes and not reference and not credited and (
        re.search(r"\b(?:su|sul|sulla|sulle|sui|che raccont[ai]|incentrat[oaie]|in cui|parl[ai] di)\b", positive, re.I)
    )
    if psychological and psychological_keyword:
        targeted_filters = {**filters, "with_keywords": ",".join(dict.fromkeys(
            [psychological_keyword, *(keyword for keyword in keywords if keyword)]
        ))}
        if targeted_filters == filters:
            discovered, targeted = [], await optional_tmdb(discover, [])
        else:
            discovered, targeted = await asyncio.gather(
                optional_tmdb(discover, []),
                optional_tmdb(discover_movies(client, targeted_filters, prioritize_recent=prioritize_recent,
                                              genre_id=required_genre, excluded_id=excluded,
                                              credited_ids=credited_ids, required_genres=required_genres,
                                              excluded_genres=excluded_genres, minimum=limit,
                                              plot_matches=plot_matches), []),
            )
        sources.append((targeted, 12, "parola chiave thriller psicologico"))
    elif open_intent:
        discovered, inferred_movies = await asyncio.gather(discover, optional_tmdb(
            discover_intent(client, positive, filters, prioritize_recent, required_genres, excluded_genres, limit), []
        ))
        sources.append((inferred_movies, 8, "temi verificati da TMDB"))
        focus = re.split(r"\b(?:su|sul|sulla|sulle|sui|che raccont[ai]|incentrat[oi]|in cui)\b",
                         positive, maxsplit=1, flags=re.I)
        terms = set(comparable_title(focus[-1]).split())
        terms -= {"film", "cerco", "vorrei", "della", "dello", "degli", "delle", "suggerisci", "consigliami"}
        roots = {term[:5] for term in terms if len(term) >= 5 and not term.isdigit()}
        discovered = [movie for movie in discovered if roots.intersection(
            word[:5] for word in comparable_title(movie["overview"]).split()
        )]
    else:
        discovered = await optional_tmdb(discover, []) if reference else await discover
    if not reference or (filters.get("with_keywords") and not lookup_themes):
        sources.append((discovered, 2 if filters.get("with_keywords") else 0, "ricerca tematica TMDB"))

    ranking_started = perf_counter()
    reference_genres = set(reference.get("genre_ids", [])) if reference else set()
    entries = {}
    scores = defaultdict(int)
    origins = defaultdict(list)
    theme_evidence = defaultdict(list)
    for movies, weight, label in sources:
        seen = set()
        for movie in movies:
            movie_id = movie.get("id")
            if (not movie_id or movie_id in seen or not movie.get("title") or not movie.get("overview")
                    or (reference and movie_id == reference["id"]) or movie.get("adult")
                    or not released_between(movie, filters)
                    or (filters.get("with_original_language")
                        and movie.get("original_language") != filters["with_original_language"])):
                continue
            movie_genres = set(movie.get("genre_ids", []))
            if movie_genres.intersection(excluded_genres) or not required_genres.issubset(movie_genres):
                continue
            if genres and not movie_genres.intersection(genres):
                continue
            if credited_ids is not None and movie_id not in credited_ids:
                continue
            synopsis_themes = thematic_matches(movie["overview"])
            if not plot_matches(movie):
                continue
            related_source = label in {"raccomandazioni TMDB", "film simili TMDB"}
            if related_source and any(name not in synopsis_themes for name in lookup_themes):
                continue
            if psychological and related_source and not any(
                cue != "indagine e mistero" for cue in psychological_cues(movie)
            ):
                continue
            seen.add(movie_id)
            theme_evidence[movie_id] = synopsis_themes
            entries[movie_id] = movie
            scores[movie_id] += weight
            if weight:
                origins[movie_id].append(label)

    def score(movie_id: int) -> tuple:
        movie = entries[movie_id]
        movie_genres = set(movie.get("genre_ids", []))
        relevance = scores[movie_id] + 2 * len(reference_genres & movie_genres)
        relevance += 4 * len(set(themes) & set(theme_evidence[movie_id]))
        cues = psychological_cues(movie)
        if psychological:
            relevance += (3 if 53 in movie_genres else 0) + 3 * len(cues)
            relevance += 3 if any(cue != "indagine e mistero" for cue in cues) else 0
            relevance -= 8 if 28 in movie_genres and 28 not in genres else 0
        released = movie.get("release_date", "")
        year = int(released[:4])
        tier = (2 if year >= today.year - 1 else int(year == today.year - 2)) if prioritize_recent else 0
        return ((tier if not reference and not psychological else 0), relevance,
                released if recent else "", tier, movie.get("vote_average") or 0)

    ordered = sorted(entries, key=score, reverse=True)
    ranking_ms = (perf_counter() - ranking_started) * 1000
    if motif_ids:
        # Discover already enforces these keywords. Check the independent TMDB similarity lists too.
        verified_by_discover = {movie["id"] for movie in discovered} if not lookup_themes and not psychological else set()
        unchecked = [movie_id for movie_id in ordered[:max(16, limit + 8)] if movie_id not in verified_by_discover]
        data = await asyncio.gather(*(optional_tmdb(tmdb_data(client, f"/movie/{movie_id}/keywords"), {})
                                      for movie_id in unchecked))
        allowed = verified_by_discover | {movie_id for movie_id, record in zip(unchecked, data)
                                          if any(str(item["id"]) in motif_ids for item in record.get("keywords", []))}
        ordered = [movie_id for movie_id in ordered if movie_id in allowed]
    if reference and filters.get("with_runtime.lte"):
        details = await asyncio.gather(*(optional_tmdb(tmdb_data(client, f"/movie/{item}"), {})
                                         for item in ordered[:max(12, limit + 6)]))
        runtime = int(filters["with_runtime.lte"])
        ordered = [item for item, detail in zip(ordered, details) if 0 < (detail.get("runtime") or 0) <= runtime]
    verified = []
    for movie_id in ordered[:max(10, limit + 6)]:
        movie = entries[movie_id]
        cues = psychological_cues(movie) if psychological else []
        matches = [name.lower() for name, (genre_id, _) in GENRES.items() if genre_id in movie.get("genre_ids", [])
                   and (genre_id in genres or genre_id in reference_genres)]
        if credited:
            credits = [f"{person['name']} {'nel cast' if role == 'cast' else 'alla regia'}"
                       for person, role, _ in credited]
            reason = "TMDB accredita " + " e ".join(credits) + "."
            if themes:
                reason += " Temi richiesti: " + ", ".join(themes) + "."
        elif cues:
            reason = "La trama richiama " + " oltre a ".join(cues[:2]) + "."
        elif lookup_themes:
            reason = "Risponde ai temi richiesti: " + ", ".join(lookup_themes) + "."
            if matches:
                reason += " Genere: " + ", ".join(matches) + "."
        elif reference and origins[movie_id]:
            reason = f"È collegato a {reference['title']} tramite {origins[movie_id][0]}."
        elif matches:
            reason = "Rientra nei generi richiesti: " + ", ".join(matches) + "."
        else:
            reason = "È tra i risultati TMDB che rispettano i criteri disponibili."
        verified.append(Movie.model_validate({**movie, "reason": reason}))
    logger.info("cinema retrieval reference_id=%s sources=%s candidates=%s",
                reference["id"] if reference else None,
                {label: len(items) for items, _, label in sources}, [movie.id for movie in verified])
    logger.info("cinema timing path=fastapi_ranking elapsed_ms=%.1f", ranking_ms)
    return CandidateSet(movies=verified, reference=reference["title"] if reference else None,
                        reference_overview=(reference.get("overview") or "") if reference else "",
                        excluded_genres=excluded_names, themes=themes)


async def semantic_shortlist(client: httpx.AsyncClient, request: ChatRequest, movies: list[Movie],
                             limit: int, reference_overview: str = "") -> list[Movie]:
    if len(movies) <= limit:
        return movies
    size = max(6, limit + 2)
    context = previous_request(request)
    query = f"{context} {request.message}".strip()
    if reference_overview:
        query += " Trama del film di riferimento: " + reference_overview[:330]
    started = perf_counter()
    response = await client.post(OLLAMA_EMBED, timeout=httpx.Timeout(10, connect=1.5), json={
        "model": EMBED_MODEL, "keep_alive": "15m",
        "input": [f"search_query: {query}", *(
            f"search_document: {movie.title}. {movie.overview[:500]}" for movie in movies
        )],
    })
    response.raise_for_status()
    vectors = response.json()["embeddings"]
    if len(vectors) != len(movies) + 1 or not vectors[0] or any(len(vector) != len(vectors[0]) for vector in vectors):
        return movies[:size]
    # Ollama returns normalized vectors, so their dot product is cosine similarity.
    measures = [sum(a * b for a, b in zip(vectors[0], vector)) for vector in vectors[1:]]
    if not all(isfinite(score) for score in measures):
        return movies[:size]
    semantic_order = sorted(range(len(movies)), key=lambda index: measures[index], reverse=True)
    ranks = {index: rank for rank, index in enumerate(semantic_order)}
    order = sorted(range(len(movies)), key=lambda index: 0.4 * index + 0.6 * ranks[index])
    logger.info("cinema semantic model=%s elapsed_ms=%.1f candidates=%s", EMBED_MODEL,
                (perf_counter() - started) * 1000, [movies[index].id for index in order[:size]])
    return [movies[index] for index in order[:size]]


def plot_evidence(movie: Movie, request: ChatRequest) -> str:
    terms = {word[:5] for word in comparable_title(request.message).split() if len(word) >= 5
             and word not in {"consigliami", "vorrei", "cerca", "simili", "senza", "film", "cerco"}}
    themes = set(thematic_matches(NEGATION.sub(" ", request.message)))
    lines = re.split(r"(?<=[.!?])\s+", movie.overview.strip())[:4]
    line = max(lines, key=lambda part: 3 * len(themes.intersection(thematic_matches(part))) +
               len(terms.intersection(word[:5] for word in comparable_title(part).split())))
    excerpt = line if len(line) <= 155 else line[:155].rsplit(" ", 1)[0] + "…"
    return excerpt


async def ranked_movies(client: httpx.AsyncClient, request: ChatRequest, candidates: CandidateSet,
                        limit: int) -> list[Movie]:
    try:
        movies = await semantic_shortlist(client, request, candidates.movies, limit, candidates.reference_overview)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        movies = candidates.movies[:max(6, limit + 2)]
    prompt = {
        "richiesta": request.message,
        "film": [[slot, movie.title, movie.release_date[:4], plot_evidence(movie, request), movie.reason]
                 for slot, movie in enumerate(movies, start=1)],
    }
    context = previous_request(request)
    if context:
        prompt["contesto"] = context
    if candidates.reference:
        prompt["riferimento"] = [candidates.reference, candidates.reference_overview[:240]]
    if candidates.themes:
        prompt["temi"] = candidates.themes
    if candidates.excluded_genres:
        prompt["escludi"] = candidates.excluded_genres
    limit = min(limit, len(movies))
    logger.info("cinema ollama request model=%s candidates=%s", MODEL, [movie.id for movie in movies])
    response = await client.post(OLLAMA, timeout=httpx.Timeout(25, connect=1.5), json={
        "model": MODEL, "stream": False,
        "keep_alive": "15m",
        "format": {
            "type": "object",
            "properties": {"scelte": {
                "type": "array", "minItems": limit, "maxItems": limit,
                "items": {"type": "integer", "enum": list(range(1, len(movies) + 1))},
            }},
            "required": ["scelte"],
        },
        "options": {"temperature": 0, "num_predict": max(64, limit * 12)},
        "messages": [
            {"role": "system", "content": f"Ordina {limit} numeri distinti per pertinenza a richiesta e riferimento. "
             "Film: [numero, titolo, anno, trama, indizio]. Valuta tutti i vincoli e la trama, non solo il genere. "
             "Thriller psicologico: tensione mentale, identità e mistero. "
             "Rispetta il periodo richiesto. A pari pertinenza preferisci gli anni recenti. JSON con scelte."},
            {"role": "user", "content": json.dumps(prompt, ensure_ascii=False, separators=(",", ":"))},
        ],
    })
    response.raise_for_status()
    result = response.json()
    slots = json.loads(result["message"]["content"])["scelte"]
    if not isinstance(slots, list):
        return []
    by_id = {movie.id: movie for movie in movies}
    valid_ids = dict.fromkeys(movies[slot - 1].id for slot in slots
                             if type(slot) is int and 1 <= slot <= len(movies))
    logger.info("cinema ollama response model=%s status=%s load_ms=%.1f prompt_ms=%.1f generation_ms=%.1f "
                "tokens=%s accepted_ids=%s", result.get("model") or MODEL, response.status_code,
                (result.get("load_duration") or 0) / 1_000_000,
                (result.get("prompt_eval_duration") or 0) / 1_000_000,
                (result.get("eval_duration") or 0) / 1_000_000,
                result.get("eval_count"), list(valid_ids))
    if not valid_ids:
        return []
    ordered = dict.fromkeys([*valid_ids, *by_id])
    return [by_id[movie_id] for movie_id in list(ordered)[:limit]]


def explain(movies: list[Movie], request: ChatRequest) -> list[Movie]:
    return [movie.model_copy(update={"reason": f'{movie.reason} Dalla trama TMDB: “{plot_evidence(movie, request)}”'})
            for movie in movies]


def quantity_note(message: str, found: int, requested: int) -> str:
    limit = min(requested, MAX_RESULTS)
    if requested > MAX_RESULTS:
        message += f" Il massimo per richiesta è {MAX_RESULTS} film."
    if found and found < limit:
        detail = "un solo film pertinente" if found == 1 else f"solo {found} film pertinenti"
        message += f" Ho trovato {detail} rispetto ai {limit} richiesti."
    return message


async def quick_recommendations(client: httpx.AsyncClient, genre: str) -> ChatResponse:
    if genre not in GENRES:
        raise HTTPException(422, "Genere non riconosciuto.")
    try:
        response = await client.get(DAILY_GENRE, params={"id": GENRES[genre][0]}, timeout=10)
        response.raise_for_status()
        movies = [Movie.model_validate({**item, "reason": f"È classificato da TMDB nel genere {genre.lower()}."})
                  for item in response.json()["movies"]]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(503, "Catalogo TMDB temporaneamente non disponibile.") from exc
    return ChatResponse(message=f"Ecco i film che ti consiglio per il genere {genre.lower()}.",
                        movies=movies, mode="catalog")


@app.post("/cinema/chat", response_model=ChatResponse)
async def chat(request: ChatRequest, client: ServiceClient):
    started = perf_counter()
    if request.quick_genre is not None:
        reply = await quick_recommendations(client, request.quick_genre)
        logger.info("cinema timing path=genre total_ms=%.1f", (perf_counter() - started) * 1000)
        return reply
    if Greeting.fullmatch(request.message):
        return ChatResponse(message="Posso aiutarti a scegliere un film. Dimmi che genere, atmosfera "
                            "o epoca preferisci. Puoi anche chiedermi un film simile a un titolo che ami.",
                            movies=[], mode="help")
    requested = requested_count(request.message)
    limit = min(requested, MAX_RESULTS)
    if limit == 0:
        return ChatResponse(message="Hai richiesto zero film.", movies=[], mode="catalog")
    try:
        selection = await candidates(client, request, limit)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(503, "Catalogo TMDB temporaneamente non disponibile.") from exc
    if not selection.movies:
        return ChatResponse(message=quantity_note("Non ho trovato film con questi criteri.", 0, requested),
                            movies=[], mode="catalog")
    retrieved = perf_counter()
    try:
        ranked = await ranked_movies(client, request, selection, limit)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        logger.warning("cinema ollama fallback model=%s error=%s", MODEL, type(exc).__name__)
        ranked = []
    finished = perf_counter()
    logger.info("cinema timing path=chat tmdb_and_filter_ms=%.1f ollama_ms=%.1f total_ms=%.1f",
                (retrieved - started) * 1000, (finished - retrieved) * 1000, (finished - started) * 1000)
    if ranked:
        message = (f"Ecco i film che ti consiglio a partire da {selection.reference}."
                   if selection.reference else "Ho scelto questi film per la tua richiesta.")
        return ChatResponse(message=quantity_note(message, len(ranked), requested),
                            movies=explain(ranked, request), mode="ai")
    movies = selection.movies[:limit]
    return ChatResponse(message=quantity_note("La selezione AI non è disponibile. Ecco i risultati dal catalogo TMDB.",
                                              len(movies), requested),
                        movies=explain(movies, request), mode="catalog")
