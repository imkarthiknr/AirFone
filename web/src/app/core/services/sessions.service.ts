import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { API_URL } from '../api';
import { SignedInSession } from '../models';

/** The devices where the signed-in account (customer or admin) is signed in. */
@Injectable({ providedIn: 'root' })
export class SessionsService {
  private readonly http = inject(HttpClient);
  private readonly base = `${inject(API_URL)}/auth`;

  list(): Observable<SignedInSession[]> {
    return this.http.get<SignedInSession[]>(`${this.base}/sessions`);
  }

  end(id: number): Observable<void> {
    return this.http.delete<void>(`${this.base}/sessions/${id}`);
  }

  endOthers(): Observable<{ signed_out: number }> {
    return this.http.post<{ signed_out: number }>(`${this.base}/logout-others`, null);
  }
}
