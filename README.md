# LABTV

LABTV è un progetto portfolio full stack per esplorare film, consultare le schede TMDB e gestire una libreria personale con acquisti e restituzioni simulati. Il profilo di sviluppo locale include un cine-assistente in italiano e selezioni giornaliere basate sul catalogo TMDB.

![Angular 21](https://img.shields.io/badge/Angular-21-DD0031?logo=angular&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-5.9-3178C6?logo=typescript&logoColor=white)
![Java 21](https://img.shields.io/badge/Java-21-E76F00)
![Spring Boot](https://img.shields.io/badge/Spring_Boot-4.1.1-6DB33F?logo=springboot&logoColor=white)
![Neon PostgreSQL](https://img.shields.io/badge/Neon-PostgreSQL-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Backend-2496ED?logo=docker&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-AI_locale-009688?logo=fastapi&logoColor=white)
![Ollama](https://img.shields.io/badge/Ollama-Qwen_2.5-111827)
![TMDB](https://img.shields.io/badge/TMDB-Catalogo-01B4E4)

[Demo pubblica su Vercel](https://labtv-omega.vercel.app/) · [API Java su Render](https://labtv-backend.onrender.com/api/test) · [Repository Spring Boot](https://github.com/fucilidanilo-rgb/labtv-backend)

## Demo online e profilo AI locale

| Ambiente | Funzionalità |
| --- | --- |
| Demo pubblica | Catalogo e ricerca per titolo, schede con trailer e cast, login, libreria, acquisti e restituzioni simulati. La registrazione pubblica è disabilitata e l'account dimostrativo usa una libreria condivisa. |
| Profilo Angular `ai-local` | Catalogo TMDB, cine-assistente, **I 3 film del giorno** e selezioni giornaliere per 12 generi. Login e libreria richiedono anche il backend Java locale. |

L'AI è disponibile nel profilo locale e va eseguita con Ollama sul proprio computer. Un servizio locale non richiede un account o crediti per l'inferenza. La consultazione di TMDB richiede una chiave e connettività.

## Architettura

```mermaid
flowchart LR
  subgraph PUB["Demo pubblica"]
    WEB["Angular 21 e TypeScript<br/>Vercel"]
    JAVA["Java 21 e Spring Boot 4.1.1<br/>Docker su Render"]
    DB[("Neon PostgreSQL")]
    WEB -->|"REST e JWT"| JAVA
    JAVA -->|"JPA e Hibernate"| DB
  end

  subgraph LOCAL["Profilo AI locale"]
    DEV["Angular · ai-local<br/>127.0.0.1:4200"]
    PROXY["Proxy TMDB · Node.js<br/>127.0.0.1:8001"]
    AI["Python 3.12 · FastAPI<br/>127.0.0.1:8000"]
    OLLAMA["Ollama · Qwen 2.5 ed embeddings<br/>127.0.0.1:11434"]
    JAVADEV["Spring Boot locale · facoltativo<br/>localhost:8080/api"]
    DEV -->|"/tmdb e /cinema/daily"| PROXY
    DEV -->|"POST /cinema/chat"| AI
    DEV -->|"REST e JWT per login e libreria"| JAVADEV
    AI -->|"Catalogo e selezioni per genere"| PROXY
    AI -->|"Chat strutturata ed embeddings"| OLLAMA
  end

  TMDB["TMDB API"]
  WEB -->|"Catalogo, ricerca e schede"| TMDB
  PROXY -->|"Richieste con chiave lato server"| TMDB
```

- **Frontend.** Angular 21 con componenti standalone, TypeScript, RxJS, Angular Router e HttpClient. La Home ritrova i film TMDB e aggiorna lo stato della libreria dopo le operazioni.
- **Backend.** Java 21 e Spring Boot 4.1.1, con controller REST, servizi, repository e persistenza JPA/Hibernate. Il backend pubblico è containerizzato con Docker su Render e usa Neon PostgreSQL.
- **Sicurezza.** Spring Security verifica i JWT. Gli endpoint di acquisto e restituzione risolvono l'utente dal token e vincolano le operazioni al suo account. BCrypt protegge le password. Angular protegge la rotta della libreria e aggiunge il bearer token solo alle chiamate Spring Boot.

## Cine-assistente

Il servizio FastAPI interpreta la richiesta, cerca candidati in TMDB e verifica i vincoli applicabili. Un passaggio semantico con `nomic-embed-text` confronta la domanda con le trame. `qwen2.5:0.5b` riordina i candidati e, in alcune ricerche aperte, propone keyword che FastAPI verifica su TMDB. La UI mostra locandina, titolo, anno, motivazione e link alla scheda.

- Riconosce quantità in cifre e in lettere. Il valore predefinito è **3**, il massimo **10**. Se i candidati pertinenti sono meno di quelli richiesti, la risposta lo segnala.
- Supporta genere, anni e decenni di uscita, temi e ambientazioni riconosciuti, richieste per attore o regista verificabili nei crediti TMDB e film simili a un titolo identificato nel catalogo.
- Combina i criteri riconosciuti ed esclude i generi negati quando indicati. Una domanda nuova è indipendente dai pulsanti dei generi. Alcune domande di seguito possono usare il contesto della conversazione corrente.
- Privilegia l'anno corrente e il precedente quando la richiesta lascia aperto il periodo. Il riconoscimento dipende dalla formulazione e la copertura di keyword, crediti e trame da TMDB.

### Esempi nella Home locale

- «Consigliami due film di fantascienza del 2025.»
- «Consigliami tre commedie romantiche di Natale.»
- «Due film di fantascienza diretti da Christopher Nolan con Michael Caine usciti tra il 2000 e il 2020.»

L'apertura della chat mostra una mascotte SVG. L'astronauta si muove leggermente durante la digitazione e la sua TV si illumina durante la ricerca, insieme allo spinner azzurro. I placeholder suggeriscono esempi a campo vuoto. L'interfaccia rispetta la preferenza per il movimento ridotto e sostituisce i risultati precedenti con quelli dell'ultima richiesta.

### Selezioni giornaliere, cache e fallback

- Home e 12 categorie ruotano alla data di `Europe/Rome`. Il proxy calcola la terna alla prima richiesta, la riusa per la giornata e conserva le selezioni recenti in `tmp/cinema-daily-selections.json`. La Home controlla il cambio di data ogni 15 secondi e al ritorno sulla scheda.
- Le categorie escludono gli ID dei tre film della Home. La rotazione evita i titoli del giorno precedente quando il catalogo offre alternative e parte dal biennio corrente, ampliando la ricerca se serve.
- FastAPI mantiene una cache breve delle letture TMDB. Se gli embeddings non sono disponibili, conserva l'ordine dei candidati verificati. Se Qwen non risponde, restituisce i risultati TMDB idonei. Con FastAPI spento rimangono disponibili il catalogo e i tre film del giorno attraverso il proxy.

## Avvio in locale

### Prerequisiti

Node.js 24 con npm, Python 3.12, Ollama e una chiave TMDB. Spring Boot e PostgreSQL di sviluppo servono solo per provare login e operazioni sulla libreria. Il cine-assistente e il catalogo possono funzionare senza di essi.

Esegui questi comandi da PowerShell nella radice del repository.

```powershell
npm.cmd ci
if (-not (Test-Path src/environments/environment.ts)) {
  Copy-Item src/environments/environment.example.ts src/environments/environment.ts
}
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r cinema-ai/requirements.txt
ollama list
```

Se i modelli non sono già installati, scaricali una volta con Ollama.

```powershell
ollama pull qwen2.5:0.5b
ollama pull nomic-embed-text
```

Crea `.env` nella radice e imposta la chiave TMDB.

```dotenv
TMDB_API_KEY=INSERISCI_LA_TUA_CHIAVE
```

Esegui un comando per terminale, dalla radice. Avvia `ollama serve` solo se Ollama non è già in ascolto sulla porta `11434`.

| Componente | Comando PowerShell | Porta |
| --- | --- | --- |
| Proxy TMDB | `npm.cmd run start:tmdb` | 8001 |
| FastAPI | `.\.venv\Scripts\python.exe -m uvicorn main:app --app-dir cinema-ai --host 127.0.0.1 --port 8000` | 8000 |
| Angular con AI | `npm.cmd run start:demo` | 4200 |

Apri [LABTV in locale](http://127.0.0.1:4200/) e scegli **Chiedi al cine-assistente**.

Per login e libreria, avvia il [backend Spring Boot](https://github.com/fucilidanilo-rgb/labtv-backend) su `localhost:8080` con un database di sviluppo e uno schema già pronto. Consenti l'origine `http://127.0.0.1:4200` tramite `CORS_ALLOWED_ORIGINS` e usa credenziali di test dedicate.

### Variabili d'ambiente

| Variabile | Utilizzo |
| --- | --- |
| `TMDB_API_KEY` | Chiave per il proxy locale in `.env`. La build pubblica la legge dall'ambiente della build. |
| `SPRING_BOOT_URL` | URL base dell'API Java per la build pubblica. Il profilo AI locale usa `http://localhost:8080/api`. |
| `DB_URL`, `DB_USERNAME`, `DB_PASSWORD` | Connessione PostgreSQL del backend Java. |
| `LABTV_JWT_SECRET` | Segreto di firma JWT del backend Java. |
| `CORS_ALLOWED_ORIGINS`, `REGISTRATION_ENABLED` | Origini ammesse dal backend e opzione di registrazione. |

Il proxy locale tiene la chiave TMDB lato server. Nella build pubblica attuale, il catalogo chiama direttamente TMDB dal browser e la chiave passata alla build finisce nel bundle. I segreti del database e di firma JWT appartengono esclusivamente all'ambiente Spring Boot. Conserva i file `.env` e gli environment Angular generati fuori da Git.

## Verifiche

```powershell
npm.cmd run test:cinema
node --test scripts/daily-movies.test.mjs
.\.venv\Scripts\python.exe -m unittest discover -s cinema-ai
npm.cmd exec -- ng build --configuration ai-local
```

I test mirati coprono l'interfaccia del cine-assistente, la ricerca con più criteri, i fallback e la rotazione sulla data italiana. `npm.cmd test -- --watch=false` esegue la suite Angular completa e attualmente si ferma su import obsoleti in alcuni test legacy. I flussi Java richiedono un'istanza con database di sviluppo.

### Collaudo della rotazione quotidiana

Dal 23 al 27 novembre 2026, una singola istanza del motore ha elaborato cinque date consecutive simulate in `Europe/Rome`, con dati reali di TMDB. Il test ha verificato **65 terne**, di cui 5 della Home e 60 distribuite tra le 12 categorie. Ogni sezione ha cambiato selezione al cambio di data e mantenuto gli stessi ID nelle richieste ripetute della stessa giornata. Nelle date provate, le categorie hanno escluso i film della Home e ogni sezione ha evitato i propri titoli del giorno precedente.

| Data italiana | Film del giorno con ID TMDB | Categorie conformi |
| --- | --- | --- |
| 23 novembre 2026 | My Dearest Assassin (`1630423`), You Can See Everything (`1765072`), L'ultima missione: Project Hail Mary (`687163`) | 12/12 |
| 24 novembre 2026 | Wildwood - I segreti del bosco proibito (`791523`), Michael (`936075`), Avatar Aang: L'ultimo dominatore dell'aria (`980431`) | 12/12 |
| 25 novembre 2026 | Swapped - Al tuo posto (`1007757`), La leggenda di Hei 2 (`1144107`), Chainsaw Man: La storia di Reze (`1218925`) | 12/12 |
| 26 novembre 2026 | Demon Slayer: Il Castello dell'Infinito - Parte 1 (`1311031`), JUJUTSU KAISEN: Hidden Inventory / Premature Death – The Movie (`1338799`), Se il nostro amore svanisse stanotte (`1466115`) | 12/12 |
| 27 novembre 2026 | La captura (`1621552`), BTS - Il ritorno (`1628123`), My Dearest Assassin (`1630423`) | 12/12 |

In Chrome, sull'anteprima locale, la Home e la categoria Thriller lasciata aperta si sono aggiornate nella stessa scheda dopo ognuno dei quattro passaggi di mezzanotte simulati. Il controllo periodico ha mostrato i nuovi ID in circa 15 secondi, senza ricaricare la pagina o riavviare i servizi.

## Autore

Danilo Fucili · [Profilo GitHub](https://github.com/fucilidanilo-rgb)
