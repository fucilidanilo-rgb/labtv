import assert from 'node:assert/strict';
import test from 'node:test';
import { cinemaGenreIds, createDailySelections } from './daily-movies.mjs';

const film = (id, release_date) => ({
  id, release_date, title: `Film ${id}`, poster_path: '/poster.jpg', overview: 'Trama'
});

test('rotazione su tre date e cache fino alla mezzanotte di Roma', async () => {
  let instant = '2026-07-15T21:59:59Z';
  let calls = 0;
  const { daily } = createDailySelections(async () => {
    calls++;
    return { results: Array.from({ length: 12 }, (_, i) => film(i + 1, '2025-05-01')) };
  }, () => new Date(instant));
  const selections = [];
  for (const [time, date] of [
    ['2026-07-15T21:59:59Z', '2026-07-15'],
    ['2026-07-15T22:00:00Z', '2026-07-16'],
    ['2026-07-16T22:00:00Z', '2026-07-17']
  ]) {
    instant = time;
    const result = await daily();
    assert.equal(result.date, date);
    assert.equal(result.movies.length, 3);
    assert.deepEqual(await daily(), result);
    selections.push(result.movies.map(movie => movie.id).join(','));
  }
  assert.equal(new Set(selections).size, 3);
  assert.equal(calls, 3);
});

test('priorità al biennio, poi anno precedente e infine catalogo storico', async () => {
  const periods = [];
  const { daily } = createDailySelections(async (_, params) => {
    periods.push(params.get('primary_release_date.gte'));
    return { results: [film(1, '2025-08-01'), film(2, '2024-08-01'),
      film(3, '2023-08-01'), film(4, '2026-12-31')] };
  }, () => new Date('2026-11-26T12:00:00Z'));
  assert.deepEqual((await daily()).movies.map(movie => movie.id), [1, 2, 3]);
  assert.deepEqual(periods, ['2025-01-01', '2024-01-01', null]);
});

test('tutti i generi e la Home ruotano per cinque giorni consecutivi', async () => {
  let instant = '2026-11-24T22:59:59Z';
  let reads = 0;
  const genres = [...cinemaGenreIds];
  const selection = createDailySelections(async (_, params) => {
    reads++;
    const genre = Number(params.get('with_genres'));
    const shared = Array.from({ length: 12 }, (_, index) => ({
      ...film(index + 1, '2025-06-01'), genre_ids: genres
    }));
    const specific = Array.from({ length: 12 }, (_, index) => ({
      ...film(genre * 100 + index + 1, '2026-01-01'), genre_ids: [genre]
    }));
    return { results: genre ? [...shared, ...specific] : shared };
  }, () => new Date(instant));
  const history = new Map(genres.map(genre => [genre, []]));
  const homeHistory = [];
  for (const time of ['2026-11-24T22:59:59Z', '2026-11-24T23:00:00Z', '2026-11-25T23:00:00Z',
    '2026-11-26T23:00:00Z', '2026-11-27T23:00:00Z']) {
    instant = time;
    const featured = await selection.daily();
    const featuredIds = new Set(featured.movies.map(movie => movie.id));
    assert.ok(featured.movies.every(movie => !(homeHistory.at(-1) ?? []).includes(movie.id)));
    homeHistory.push([...featuredIds]);
    for (const genre of genres) {
      const before = reads;
      const [a, b] = await Promise.all([selection.genre(genre), selection.genre(genre)]);
      assert.equal(reads - before, 1);
      assert.deepEqual(a, b);
      assert.equal(a.date, featured.date);
      assert.equal(a.movies.length, 3);
      const ids = a.movies.map(movie => movie.id);
      assert.equal(new Set(ids).size, 3);
      const previous = history.get(genre).at(-1) ?? [];
      for (const movie of a.movies) {
        assert.ok(movie.genre_ids.includes(genre));
        assert.ok(!featuredIds.has(movie.id));
        assert.ok(!previous.includes(movie.id));
      }
      history.get(genre).push(ids);
    }
  }
  for (const days of history.values()) {
    assert.equal(new Set(days.map(ids => ids.toSorted().join(','))).size, 5);
  }
});

test('un nuovo processo riusa le terne salvate e conserva la selezione precedente al cambio data', async () => {
  let instant = '2026-11-26T22:59:59Z';
  const snapshots = [];
  let calls = 0;
  const fetchTmdb = async (_, params) => {
    calls++;
    const genre = Number(params.get('with_genres'));
    const results = Array.from({ length: 12 }, (_, index) => ({
      ...film(index + 1, '2025-06-01'), genre_ids: genre ? [genre] : [53]
    }));
    return { results: calls % 2 ? results : results.reverse() };
  };
  const original = createDailySelections(fetchTmdb, () => new Date(instant), { save: entry => snapshots.push(entry) });
  const oldHome = await original.daily();
  const oldGenre = await original.genre(53);
  const before = calls;
  const restarted = createDailySelections(fetchTmdb, () => new Date(instant), { snapshots });
  assert.deepEqual(await restarted.daily(), oldHome);
  assert.deepEqual(await restarted.genre(53), oldGenre);
  assert.equal(calls, before);

  instant = '2026-11-26T23:00:00Z';
  const today = await restarted.daily();
  const genre = await restarted.genre(53);
  assert.equal(today.date, '2026-11-27');
  for (const movie of today.movies) assert.ok(!oldHome.movies.some(old => old.id === movie.id));
  for (const movie of genre.movies) {
    assert.ok(!oldGenre.movies.some(old => old.id === movie.id));
    assert.ok(!today.movies.some(featured => featured.id === movie.id));
  }
});
