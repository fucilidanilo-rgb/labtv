const romeDate = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Rome' });

export const cinemaGenreIds = new Set([28, 12, 16, 35, 18, 878, 14, 27, 9648, 10749, 53, 99]);

export function createDailySelections(fetchTmdb, now = () => new Date(), { snapshots = [], save = () => {} } = {}) {
  const days = new Map();

  for (const { genre, selection } of snapshots) {
    if ((genre !== null && !cinemaGenreIds.has(genre)) || !/^\d{4}-\d{2}-\d{2}$/.test(selection?.date) ||
        selection?.movies?.length !== 3) continue;
    if (!days.has(selection.date)) days.set(selection.date, new Map());
    days.get(selection.date).set(genre, Promise.resolve(selection));
  }

  function rotate(candidates, day) {
    const start = (day * 3) % candidates.length;
    return [...candidates.slice(start), ...candidates.slice(0, start)];
  }

  async function select(date, genre, excluded, previous) {
    const year = Number(date.slice(0, 4));
    const day = Math.floor(Date.parse(date) / 86_400_000);
    const periods = [
      [`${year - 1}-01-01`, date],
      [`${year - 2}-01-01`, `${year - 2}-12-31`],
      ['', `${year - 3}-12-31`]
    ];
    const movies = new Map();
    const repeats = new Map();
    for (const [from, through] of periods) {
      const params = new URLSearchParams({
        language: 'it-IT', sort_by: 'vote_average.desc', 'vote_count.gte': '100',
        include_adult: 'false', 'primary_release_date.lte': through
      });
      if (from) params.set('primary_release_date.gte', from);
      if (genre) params.set('with_genres', String(genre));
      const { results, total_pages: pages } = await fetchTmdb('/discover/movie', params);
      const eligible = movie => movie.id && movie.title && movie.poster_path && movie.overview?.trim() &&
          !movie.adult && movie.release_date && movie.release_date <= through && movie.release_date >= from &&
          (!genre || movie.genre_ids?.includes(genre));
      const pool = new Map(results.filter(eligible).map(movie => [movie.id, movie]));
      // Fetch a second page only when the first is too small for a different trio.
      if ((pages ?? 1) > 1 && [...pool.keys()].filter(id => !excluded.has(id)).length < 9) {
        params.set('page', '2');
        const next = await fetchTmdb('/discover/movie', params);
        for (const movie of next.results.filter(eligible)) pool.set(movie.id, movie);
      }
      // TMDB can reorder the vote ranking overnight. Keep the rotation order independent of that ranking.
      const candidates = [...pool.values()].sort((a, b) => a.id - b.id);
      if (!candidates.length) continue;
      const priorDate = new Date((day - 1) * 86_400_000).toISOString().slice(0, 10);
      const priorPool = candidates.filter(movie => movie.release_date <= priorDate);
      const yesterday = previous ?? new Set((priorPool.length ? rotate(priorPool, day - 1).slice(0, 3) : [])
        .map(movie => movie.id));
      const ordered = rotate(candidates, day).filter(movie => !excluded.has(movie.id));
      for (const movie of ordered) {
        if (yesterday.has(movie.id)) {
          repeats.set(movie.id, movie);
          continue;
        }
        movies.set(movie.id, movie);
        if (movies.size === 3) return { date, movies: [...movies.values()] };
      }
    }
    for (const movie of repeats.values()) {
      movies.set(movie.id, movie);
      if (movies.size === 3) return { date, movies: [...movies.values()] };
    }
    throw new Error('Selezione giornaliera insufficiente');
  }

  function forDate() {
    const date = romeDate.format(now());
    const yesterday = new Date(Date.parse(date) - 86_400_000).toISOString().slice(0, 10);
    for (const key of days.keys()) {
      if (key !== date && key !== yesterday) days.delete(key);
    }
    if (!days.has(date)) days.set(date, new Map());
    return { date, today: days.get(date), yesterday: days.get(yesterday) };
  }

  function getSelection(genre, context = forDate()) {
    const { date, today, yesterday } = context;
    if (!today.has(genre)) {
      let daily;
      if (genre) daily = getSelection(null, context);
      const previous = yesterday?.get(genre);
      const selection = Promise.all([daily, previous?.catch(() => undefined)]).then(([featured, old]) =>
        select(date, genre, new Set(featured?.movies.map(movie => movie.id)),
          old && new Set(old.movies.map(movie => movie.id)))
      ).then(result => {
        save({ genre, selection: result });
        return result;
      }).catch(error => {
        if (today.get(genre) === selection) today.delete(genre);
        throw error;
      });
      today.set(genre, selection);
    }
    return today.get(genre);
  }

  return {
    daily: () => getSelection(null),
    genre: id => {
      if (!cinemaGenreIds.has(id)) throw new RangeError('Genere non riconosciuto');
      return getSelection(id);
    }
  };
}
