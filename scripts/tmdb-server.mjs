import { createServer } from 'node:http';
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises';
import { cinemaGenreIds, createDailySelections } from './daily-movies.mjs';

const apiKey = process.env.TMDB_API_KEY?.trim();
const tmdb = 'https://api.themoviedb.org/3';
const movieEndpoint = /^\/movie\/\d+(?:\/(?:videos|credits|recommendations|similar|keywords))?$/;
const personCredits = /^\/person\/\d+\/movie_credits$/;
const allowedParams = new Set(['language', 'query', 'with_genres', 'page',
  'sort_by', 'vote_count.gte', 'include_adult', 'with_runtime.lte', 'with_keywords',
  'primary_release_date.gte', 'primary_release_date.lte', 'with_original_language', 'with_cast', 'with_crew']);

async function fetchTmdb(path, params = new URLSearchParams()) {
  if (!apiKey) throw new Error('Chiave TMDB assente');
  const url = new URL(tmdb + path);
  for (const [key, value] of params) {
    if (allowedParams.has(key)) url.searchParams.set(key, value);
  }
  url.searchParams.set('api_key', apiKey);
  const response = await fetch(url, { signal: AbortSignal.timeout(7000) });
  if (!response.ok) throw new Error('TMDB non disponibile');
  return response.json();
}

const snapshotDirectory = new URL('../tmp/', import.meta.url);
const snapshotFile = new URL('cinema-daily-selections.json', snapshotDirectory);
const pendingFile = new URL(`cinema-daily-selections.${process.pid}.tmp`, snapshotDirectory);
let stored = [];
try {
  const data = JSON.parse(await readFile(snapshotFile, 'utf8'));
  if (Array.isArray(data)) stored = data.filter(row => row && typeof row.selection?.date === 'string');
} catch (error) {
  if (error.code !== 'ENOENT') console.warn('Cache delle selezioni giornaliere non leggibile');
}

let pendingWrite = Promise.resolve();
function saveSelection(snapshot) {
  const { genre, selection: { date } } = snapshot;
  stored = [...stored.filter(row => row.genre !== genre || row.selection.date !== date), snapshot];
  const retained = [...new Set(stored.map(row => row.selection.date))].sort().slice(-2);
  stored = stored.filter(row => retained.includes(row.selection.date));
  pendingWrite = pendingWrite.then(async () => {
    await mkdir(snapshotDirectory, { recursive: true });
    await writeFile(pendingFile, JSON.stringify(stored), 'utf8');
    await rename(pendingFile, snapshotFile);
  }).catch(() => console.warn('Cache delle selezioni giornaliere non salvata'));
}

const selections = createDailySelections(fetchTmdb, undefined, { snapshots: stored, save: saveSelection });

function json(response, status, body) {
  response.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
  response.end(JSON.stringify(body));
}

createServer(async (request, response) => {
  const url = new URL(request.url, 'http://127.0.0.1');
  if (request.method !== 'GET') return json(response, 405, { detail: 'Metodo non consentito' });
  if (url.pathname === '/health') return json(response, 200, { configured: Boolean(apiKey) });
  try {
    if (url.pathname === '/cinema/daily') return json(response, 200, await selections.daily());
    if (url.pathname === '/cinema/daily-genre') {
      const genre = Number(url.searchParams.get('id'));
      if (!cinemaGenreIds.has(genre)) return json(response, 422, { detail: 'Genere non riconosciuto' });
      return json(response, 200, await selections.genre(genre));
    }
    const path = url.pathname.slice('/tmdb'.length);
    if (url.pathname.startsWith('/tmdb/') &&
      (path === '/discover/movie' || path === '/search/movie' ||
        path === '/search/keyword' || path === '/search/person' || movieEndpoint.test(path) ||
        personCredits.test(path))) {
      return json(response, 200, await fetchTmdb(path, url.searchParams));
    }
    json(response, 404, { detail: 'Risorsa non trovata' });
  } catch {
    json(response, 502, { detail: 'Catalogo TMDB temporaneamente non disponibile' });
  }
}).listen(8001, '127.0.0.1', () => console.log('Proxy TMDB su http://127.0.0.1:8001'));
