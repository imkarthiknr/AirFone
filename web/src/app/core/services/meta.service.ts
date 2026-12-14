import { HttpClient } from '@angular/common/http';
import { Injectable, computed, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { catchError, of } from 'rxjs';
import { API_URL } from '../api';
import { Meta } from '../models';

const OFFLINE: Meta = {
  version: '',
  demo_mode: false,
  persistent_storage: false,
  sentry_dsn: null,
  environment: '',
  demo_accounts: [],
  demo_admin: null,
};

/** Server facts the UI adapts to, chiefly whether this is the public demo. Fetched once. */
@Injectable({ providedIn: 'root' })
export class MetaService {
  private readonly http = inject(HttpClient);
  private readonly api = inject(API_URL);

  readonly meta = toSignal<Meta | null, null>(
    this.http.get<Meta>(`${this.api}/meta`).pipe(catchError(() => of(OFFLINE))),
    { initialValue: null },
  );
  readonly demo = computed(() => this.meta()?.demo_mode ?? false);
  readonly persistent = computed(() => this.meta()?.persistent_storage ?? false);
}
