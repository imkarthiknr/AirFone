import { scrub } from './monitoring';

describe('monitoring', () => {
  it('drops query strings and request bodies before reporting', () => {
    const event = scrub({
      request: { url: 'https://airfone.example/reset-password?token=secret', data: { a: 1 } },
    });
    expect(event.request?.url).toBe('https://airfone.example/reset-password');
    expect(event.request?.data).toBeUndefined();
  });
});
