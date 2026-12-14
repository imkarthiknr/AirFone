import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { MetaService } from '../core/services/meta.service';

/** A thin notice on the public demo server: what resets, and that payments are simulated. */
@Component({
  selector: 'app-demo-banner',
  template: `
    @if (meta.demo()) {
      <p class="demo-banner" role="note">
        <b>Live demo.</b>
        @if (meta.persistent()) {
          Your own sign-ups are kept, and the demo accounts reset every night.
        } @else {
          Data resets when the server restarts.
        }
        Payments are simulated: use test card <span class="mono">4242 4242 4242 4242</span>.
      </p>
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    .demo-banner {
      margin: 0;
      padding: 0.45rem 1rem;
      font-size: 0.85rem;
      text-align: center;
      color: var(--warning);
      background: var(--warning-soft);
      border-bottom: 1px solid color-mix(in srgb, var(--warning) 25%, transparent);
    }
  `,
})
export class DemoBannerComponent {
  protected readonly meta = inject(MetaService);
}
