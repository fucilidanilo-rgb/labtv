import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { Cinema } from './cinema';

describe('Cinema', () => {
  let fixture: ComponentFixture<Cinema>;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [Cinema],
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()]
    });
    fixture = TestBed.createComponent(Cinema);
    http = TestBed.inject(HttpTestingController);
    fixture.detectChanges();
  });

  afterEach(() => http.verify());

  it('ruota gli esempi solo a campo vuoto e sospende la rotazione durante la scrittura', () => {
    http.expectOne('/cinema/daily').flush({ date: '', movies: [] });
    vi.useFakeTimers();
    try {
      const cinema = fixture.componentInstance;
      cinema.chatOpen.set(true);
      fixture.detectChanges();
      const element: HTMLElement = fixture.nativeElement;
      const input = element.querySelector<HTMLInputElement>('#cinema-search')!;
      const examples = Array.from(element.querySelectorAll('.chat-examples li'), item => item.textContent.trim());
      expect(examples).toEqual(cinema.searchExamples);
      expect(input.placeholder).toBe(examples[0]);
      for (const example of [...examples.slice(1), examples[0]]) {
        vi.advanceTimersByTime(5_000);
        fixture.detectChanges();
        expect(input.placeholder).toBe(example);
      }

      input.dispatchEvent(new Event('focus'));
      input.value = 'Una domanda';
      input.dispatchEvent(new Event('input', { bubbles: true }));
      fixture.detectChanges();
      vi.advanceTimersByTime(10_000);
      fixture.detectChanges();
      expect(input.placeholder).toBe(examples[0]);
      expect(input.value).toBe('Una domanda');

      input.dispatchEvent(new Event('blur'));
      fixture.detectChanges();
      vi.advanceTimersByTime(5_000);
      fixture.detectChanges();
      expect(input.placeholder).toBe(examples[0]);
    } finally {
      fixture.componentInstance.chatOpen.set(false);
      fixture.detectChanges();
      vi.useRealTimers();
    }
  });

  it('mostra il mascot per 720 ms e poi apre il pannello', () => {
    http.expectOne('/cinema/daily').flush({ date: '', movies: [] });
    vi.useFakeTimers();
    vi.stubGlobal('matchMedia', () => ({ matches: false }));
    try {
      const element: HTMLElement = fixture.nativeElement;
      const button = element.querySelector<HTMLButtonElement>('[aria-controls="cinema-chat"]')!;
      const panel = element.querySelector<HTMLElement>('#cinema-chat')!;
      button.click();
      fixture.detectChanges();
      expect(element.querySelector('.chat-mascot')).not.toBeNull();
      expect(panel.hidden).toBe(true);
      vi.advanceTimersByTime(720);
      fixture.detectChanges();
      expect(element.querySelector('.chat-mascot')).toBeNull();
      expect(panel.hidden).toBe(false);
      expect(button.getAttribute('aria-expanded')).toBe('true');
    } finally {
      vi.useRealTimers();
      vi.unstubAllGlobals();
    }
  });

  it('apre subito il pannello con movimento ridotto', () => {
    http.expectOne('/cinema/daily').flush({ date: '', movies: [] });
    vi.stubGlobal('matchMedia', () => ({ matches: true }));
    try {
      const element: HTMLElement = fixture.nativeElement;
      element.querySelector<HTMLButtonElement>('[aria-controls="cinema-chat"]')!.click();
      fixture.detectChanges();
      expect(element.querySelector('.chat-mascot')).toBeNull();
      expect(element.querySelector<HTMLElement>('#cinema-chat')!.hidden).toBe(false);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('mostra solo i generi originali e invia le tematiche dal campo di ricerca', () => {
    http.expectOne('/cinema/daily').flush({ date: '', movies: [] });
    const element: HTMLElement = fixture.nativeElement;
    element.querySelector<HTMLButtonElement>('[aria-controls="cinema-chat"]')!.click();
    fixture.detectChanges();
    const genres = Array.from(element.querySelectorAll('.genres button'), button => button.textContent.trim());
    expect(genres).toEqual([
      'Azione', 'Avventura', 'Animazione', 'Commedia', 'Dramma', 'Fantascienza',
      'Fantasy', 'Horror', 'Giallo', 'Romantico', 'Thriller', 'Documentario'
    ]);
    const cinema = fixture.componentInstance;
    cinema.message = 'Film di Natale';
    cinema.send();
    const christmas = http.expectOne('/cinema/chat');
    expect(christmas.request.body.message).toBe('Film di Natale');
    expect(christmas.request.body.quick_genre).toBeUndefined();
    christmas.flush({ mode: 'ai', message: 'Film di Natale', movies: [] });
    fixture.detectChanges();
    expect(element.textContent).toContain('Film di Natale');
  });

  it('mostra i tre film anche se FastAPI non è raggiungibile', () => {
    const date = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Rome' }).format(new Date());
    const movies = [1, 2, 3].map(id => ({
      id, title: `Film ${id}`, poster_path: '/poster.jpg', overview: `Trama ${id}`
    }));
    http.expectOne('/cinema/daily').flush({ date, movies });
    const cinema = fixture.componentInstance;
    cinema.chatOpen.set(true);
    cinema.message = 'Consigliami un film';
    cinema.send();
    http.expectOne('/cinema/chat').flush('offline', { status: 502, statusText: 'Bad Gateway' });
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelectorAll('.daily-film')).toHaveLength(3);
    expect(fixture.nativeElement.textContent).toContain('Assistente temporaneamente indisponibile');
    expect(cinema.message).toBe('Consigliami un film');
  });

  it('manda il contesto senza ereditare il genere del pulsante nella ricerca testuale', () => {
    http.expectOne('/cinema/daily').flush({ date: '', movies: [] });
    const cinema = fixture.componentInstance;
    cinema.selectGenre('Fantascienza');
    http.expectOne('/cinema/chat').flush({ mode: 'ai', message: 'Film di fantascienza.', movies: [] });
    cinema.message = 'Cerco qualcosa ambientato nello spazio';
    cinema.send();
    const first = http.expectOne('/cinema/chat');
    expect(first.request.body.genres).toEqual([]);
    first.flush({ mode: 'ai', message: 'Ecco alcuni film.', movies: [] });

    cinema.message = 'Sotto 100 minuti';
    cinema.send();
    const second = http.expectOne('/cinema/chat');
    expect(second.request.body.context).toEqual(['Cerco qualcosa ambientato nello spazio']);
    second.flush({ mode: 'catalog', message: 'Ecco i risultati.', movies: [] });
  });

  it('carica tre film al clic e sostituisce il risultato cambiando genere', () => {
    http.expectOne('/cinema/daily').flush({ date: '', movies: [] });
    const element: HTMLElement = fixture.nativeElement;
    element.querySelector<HTMLButtonElement>('[aria-controls="cinema-chat"]')!.click();
    fixture.detectChanges();
    const clickGenre = (label: string) => {
      const buttons = Array.from(element.querySelectorAll<HTMLButtonElement>('.genres button'));
      buttons.find(button => button.textContent.trim() === label)!.click();
      fixture.detectChanges();
    };
    const reply = (label: string) => ({
      mode: 'ai', message: label,
      movies: [1, 2, 3].map(id => ({ id, title: `${label} ${id}`, release_date: '' }))
    });

    clickGenre('Thriller');
    const thriller = http.expectOne('/cinema/chat');
    expect(thriller.request.body).toEqual({
      message: 'Consigliami tre film.', genres: ['Thriller'], context: [], quick_genre: 'Thriller'
    });
    expect(element.querySelector('.chat-spinner')).not.toBeNull();
    expect(element.querySelector('.conversation')!.textContent).toContain('Sto cercando i film perfetti per te...');
    thriller.flush(reply('Thriller'));
    fixture.detectChanges();
    expect(element.querySelectorAll('.recommendations li')).toHaveLength(3);

    clickGenre('Commedia');
    const comedy = http.expectOne('/cinema/chat');
    expect(element.querySelectorAll('.recommendations li')).toHaveLength(0);
    expect(element.querySelector('.chat-spinner')).not.toBeNull();

    clickGenre('Fantascienza');
    expect(comedy.cancelled).toBe(true);
    http.expectOne('/cinema/chat').flush(reply('Fantascienza'));
    fixture.detectChanges();
    const titles = Array.from(element.querySelectorAll('.recommendations a'), link => link.textContent.trim());
    expect(titles).toEqual(['Fantascienza 1', 'Fantascienza 2', 'Fantascienza 3']);
    expect(element.querySelector('.chat-spinner')).toBeNull();
    expect(element.querySelector('input')!.value).toBe('');
  });

  it('mostra solo la nuova richiesta, deduplica i clic e toglie lo spinner in caso di errore', () => {
    http.expectOne('/cinema/daily').flush({ date: '', movies: [] });
    const element: HTMLElement = fixture.nativeElement;
    const cinema = fixture.componentInstance;
    cinema.chatOpen.set(true);
    cinema.message = 'Un mistero';
    cinema.send();
    http.expectOne('/cinema/chat').flush({ mode: 'ai', message: 'Prima risposta', movies: [] });
    fixture.detectChanges();
    expect(element.textContent).toContain('Prima risposta');

    cinema.message = 'Una commedia';
    cinema.send();
    const obsolete = http.expectOne('/cinema/chat');
    cinema.selectGenre('Thriller');
    cinema.selectGenre('Thriller');
    const current = http.expectOne('/cinema/chat');
    fixture.detectChanges();
    expect(obsolete.cancelled).toBe(true);
    expect(element.querySelectorAll('.user-message')).toHaveLength(1);
    expect(element.querySelector('.user-message')!.textContent).toContain('Thriller');
    expect(element.textContent).not.toContain('Prima risposta');
    expect(element.querySelector('.chat-spinner')).not.toBeNull();
    current.flush('offline', { status: 503, statusText: 'Service Unavailable' });
    fixture.detectChanges();
    expect(element.querySelector('.chat-spinner')).toBeNull();
    expect(element.textContent).toContain('Assistente temporaneamente indisponibile');
  });

  it('aggiorna Home e categoria alla data italiana successiva, lasciando dinamica la chat', () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    try {
      const cinema = fixture.componentInstance;
      vi.setSystemTime(new Date('2026-11-24T22:59:59Z'));
      http.expectOne('/cinema/daily').flush({ date: '2026-11-24', movies: [] });
      cinema.selectGenre('Thriller');
      const reply = { mode: 'catalog', message: 'Film del genere', movies: [] };
      http.expectOne('/cinema/chat').flush(reply);

      document.dispatchEvent(new Event('visibilitychange'));
      http.expectNone('/cinema/chat');
      http.expectNone('/cinema/daily');

      vi.setSystemTime(new Date('2026-11-24T23:00:00Z'));
      document.dispatchEvent(new Event('visibilitychange'));
      http.expectOne('/cinema/daily').flush({ date: '2026-11-25', movies: [] });
      const refresh = http.expectOne('/cinema/chat');
      expect(refresh.request.body.quick_genre).toBe('Thriller');
      refresh.flush(reply);

      cinema.message = 'Cerco un film simile a Shutter Island';
      cinema.send();
      http.expectOne('/cinema/chat').flush({ ...reply, mode: 'ai' });
      vi.setSystemTime(new Date('2026-11-25T23:00:00Z'));
      document.dispatchEvent(new Event('visibilitychange'));
      http.expectOne('/cinema/daily').flush({ date: '2026-11-26', movies: [] });
      http.expectNone('/cinema/chat');
    } finally {
      vi.useRealTimers();
    }
  });
});
