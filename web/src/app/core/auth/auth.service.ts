import { HttpClient } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { Observable, catchError, finalize, firstValueFrom, of, shareReplay, tap } from 'rxjs';
import { API_URL } from '../api';
import { Role } from '../models';

interface Session {
  token: string;
  role: Role;
  /** Display name: customer mobile number or admin username. */
  label: string;
}

export interface TokenResponse {
  access_token: string;
  role: Role;
  label?: string;
  expires_in?: number;
}

/**
 * Not a secret: only says this browser signed in before, so a refresh is worth trying on
 * start-up. The real credential is the refresh token, in an httpOnly cookie that scripts can't
 * read, and the short-lived access token lives in memory only.
 */
const HINT_KEY = 'airfone.signedIn';

function readHint(): Role | null {
  try {
    const v = localStorage.getItem(HINT_KEY);
    return v === 'customer' || v === 'admin' ? v : null;
  } catch {
    return null;
  }
}

function writeHint(role: Role | null): void {
  try {
    if (role) localStorage.setItem(HINT_KEY, role);
    else localStorage.removeItem(HINT_KEY);
  } catch {
    /* storage unavailable: the session just won't survive a reload */
  }
}

/** Holds the signed-in session (customer OR admin) in a signal. */
@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly http = inject(HttpClient);
  private readonly router = inject(Router);
  private readonly api = inject(API_URL);
  private readonly session = signal<Session | null>(null);
  private refreshing: Observable<TokenResponse | null> | null = null;

  readonly token = computed(() => this.session()?.token ?? null);
  readonly role = computed(() => this.session()?.role ?? null);
  readonly label = computed(() => this.session()?.label ?? '');
  readonly isCustomer = computed(() => this.role() === 'customer');
  readonly isAdmin = computed(() => this.role() === 'admin');

  login(mobileNo: string, password: string): Observable<TokenResponse> {
    return this.http
      .post<TokenResponse>(`${this.api}/auth/login`, { mobile_no: mobileNo, password })
      .pipe(tap((r) => this.accept(r, mobileNo)));
  }

  adminLogin(username: string, password: string, code?: string): Observable<TokenResponse> {
    const body = code ? { username, password, code } : { username, password };
    return this.http
      .post<TokenResponse>(`${this.api}/auth/admin/login`, body)
      .pipe(tap((r) => this.accept(r, username)));
  }

  /**
   * Swap the refresh cookie for a new access token. Calls made at the same time share one
   * request (two at once would look like a stolen token). Emits null when the session ended.
   */
  refresh(): Observable<TokenResponse | null> {
    this.refreshing ??= this.http.post<TokenResponse>(`${this.api}/auth/refresh`, null).pipe(
      tap((r) => this.accept(r, r.label ?? this.label())),
      catchError(() => {
        this.clear();
        return of(null);
      }),
      finalize(() => (this.refreshing = null)),
      shareReplay(1),
    );
    return this.refreshing;
  }

  /** On start-up: pick the session back up if this browser was signed in. */
  restore(): Promise<unknown> {
    return readHint() ? firstValueFrom(this.refresh()) : Promise.resolve();
  }

  setLabel(label: string): void {
    const s = this.session();
    if (s) this.session.set({ ...s, label });
  }

  logout(redirect = true): void {
    const wasAdmin = this.isAdmin();
    if (this.session() || readHint()) {
      // Ends the session on the server and clears the cookie. Fire and forget: signing out
      // here happens either way.
      this.http.post(`${this.api}/auth/logout`, null).subscribe({ error: () => undefined });
    }
    this.clear();
    if (redirect) this.router.navigateByUrl(wasAdmin ? '/admin/login' : '/login');
  }

  /** Forget the session locally, e.g. when the server says it has ended. */
  clear(): void {
    this.session.set(null);
    writeHint(null);
  }

  private accept(r: TokenResponse, fallbackLabel: string): void {
    this.session.set({ token: r.access_token, role: r.role, label: r.label || fallbackLabel });
    writeHint(r.role);
  }
}
