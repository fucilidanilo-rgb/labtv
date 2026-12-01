import { DatePipe, NgTemplateOutlet } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, computed, DestroyRef, effect, inject, OnInit, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { catchError, finalize, map, of, Subject, switchMap, timeout } from 'rxjs';

import { environment } from '../../../environments/environment';
import { Movie } from '../../models/movie';

type CinemaMovie = Omit<Movie, 'poster_path'> & { poster_path: string | null };

interface DailySelection {
  date: string;
  movies: CinemaMovie[];
}

interface CinemaReply {
  message: string;
  movies: (CinemaMovie & { reason: string })[];
  mode: 'ai' | 'catalog' | 'help';
}

interface CinemaSearch {
  label: string;
  message: string;
  genres: string[];
  context: string[];
  quick_genre?: string;
  date?: string;
}

type SearchResult =
  | { search: CinemaSearch; status: 'loading' | 'error' }
  | { search: CinemaSearch; status: 'ready'; reply: CinemaReply };

@Component({
  selector: 'app-cinema',
  imports: [FormsModule, RouterLink, DatePipe, NgTemplateOutlet],
  templateUrl: './cinema.html',
  styleUrl: './cinema.css'
})
export class Cinema implements OnInit {
  private readonly http = inject(HttpClient);
  private readonly destroyRef = inject(DestroyRef);
  private readonly dateFormat = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Rome' });
  private dailyLoading = false;
  private introTimer?: ReturnType<typeof setTimeout>;
  private readonly searches = new Subject<CinemaSearch>();
  private context: string[] = [];

  readonly imageBaseUrl = environment.imagesBaseUrl;
  readonly genres = [
    'Azione', 'Avventura', 'Animazione', 'Commedia', 'Dramma', 'Fantascienza',
    'Fantasy', 'Horror', 'Giallo', 'Romantico', 'Thriller', 'Documentario'
  ];
  readonly selectedGenre = signal<string | null>(null);
  readonly daily = signal<DailySelection | null>(null);
  readonly dailyError = signal(false);
  readonly chatOpen = signal(false);
  readonly introVisible = signal(false);
  private readonly searchResult = signal<SearchResult | null>(null);
  readonly latestRequest = computed(() => this.searchResult()?.search.label);
  readonly latestReply = computed(() => {
    const result = this.searchResult();
    return result?.status === 'ready' ? result.reply : null;
  });
  readonly chatBusy = computed(() => this.searchResult()?.status === 'loading');
  readonly chatError = computed(() => this.searchResult()?.status === 'error');
  readonly searchExamples = [
    'Consigliami un film di fantascienza.',
    'Consigliami una commedia del 2025.',
    'Consigliami due film romantici del 2026.',
    "Consigliami un thriller degli anni '90."
  ];
  readonly composerFocused = signal(false);
  private readonly exampleIndex = signal(0);
  readonly searchPlaceholder = computed(() => this.searchExamples[this.exampleIndex()]);
  message = '';

  constructor() {
    effect(onCleanup => {
      if (!this.chatOpen() || this.composerFocused() || this.chatBusy()) return;
      const timer = setInterval(() => {
        if (!this.message) this.exampleIndex.update(index => (index + 1) % this.searchExamples.length);
      }, 5_000);
      onCleanup(() => clearInterval(timer));
    });
  }

  ngOnInit(): void {
    this.searches.pipe(
      switchMap(search => this.http.post<CinemaReply>('/cinema/chat', {
        message: search.message,
        genres: search.genres,
        context: search.context,
        quick_genre: search.quick_genre
      }).pipe(
        timeout(search.quick_genre ? 12_000 : 50_000),
        map((reply): SearchResult => ({ search, reply, status: 'ready' })),
        catchError(() => of<SearchResult>({ search, status: 'error' }))
      )),
      takeUntilDestroyed(this.destroyRef)
    ).subscribe(result => {
      this.searchResult.set(result);
      if (result.search.quick_genre) return;
      if (result.status === 'ready' && result.reply.mode !== 'help') {
        this.context = [...this.context, result.search.message].slice(-3);
      } else if (result.status === 'error' && !this.message) {
        this.message = result.search.message;
      }
    });

    this.refreshDaily();
    const refresh = () => {
      this.refreshDaily();
      const visible = this.searchResult()?.search;
      if (visible?.quick_genre && visible.date !== this.romeDate()) {
        this.selectGenre(visible.quick_genre);
      }
    };
    const timer = setInterval(refresh, 15_000);
    document.addEventListener('visibilitychange', refresh);
    window.addEventListener('focus', refresh);
    this.destroyRef.onDestroy(() => clearInterval(timer));
    this.destroyRef.onDestroy(() => clearTimeout(this.introTimer));
    this.destroyRef.onDestroy(() => document.removeEventListener('visibilitychange', refresh));
    this.destroyRef.onDestroy(() => window.removeEventListener('focus', refresh));
  }

  toggleChat(): void {
    if (this.chatOpen()) {
      this.chatOpen.set(false);
      return;
    }
    if (this.introVisible()) return;
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      this.chatOpen.set(true);
      return;
    }
    this.introVisible.set(true);
    this.introTimer = setTimeout(() => {
      this.introVisible.set(false);
      this.chatOpen.set(true);
    }, 720);
  }

  private romeDate(): string {
    return this.dateFormat.format(new Date());
  }

  refreshDaily(): void {
    const requestedDate = this.romeDate();
    if (this.dailyLoading || this.daily()?.date === requestedDate) return;
    this.dailyLoading = true;
    this.daily.set(null);
    this.dailyError.set(false);
    this.http.get<DailySelection>('/cinema/daily').pipe(
      timeout(10_000),
      takeUntilDestroyed(this.destroyRef),
      finalize(() => { this.dailyLoading = false; })
    ).subscribe({
      next: selection => {
        if (selection.date === this.romeDate()) {
          this.daily.set(selection);
        } else if (requestedDate !== this.romeDate()) {
          queueMicrotask(() => this.refreshDaily());
        }
      },
      error: () => {
        this.daily.set(null);
        this.dailyError.set(true);
      }
    });
  }

  selectGenre(genre: string): void {
    this.selectedGenre.set(genre);
    this.startSearch({
      label: genre, message: 'Consigliami tre film.', genres: [genre], context: [], quick_genre: genre,
      date: this.romeDate()
    });
  }

  send(): void {
    const request = this.message.trim();
    if (!request) return;
    this.selectedGenre.set(null);
    this.message = '';
    this.startSearch({
      label: request, message: request, genres: [], context: this.context
    });
  }

  private startSearch(search: CinemaSearch): void {
    const active = this.searchResult();
    if (active?.status === 'loading' && active.search.message === search.message &&
        active.search.quick_genre === search.quick_genre && active.search.genres[0] === search.genres[0] &&
        active.search.date === search.date) return;
    this.searchResult.set({ search, status: 'loading' });
    this.searches.next(search);
  }
}
