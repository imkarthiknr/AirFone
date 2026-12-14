import { HttpErrorResponse, HttpHeaders } from '@angular/common/http';
import { errorMessage, fieldErrors } from './http-error';

describe('http-error', () => {
  it('uses the API detail, or friendly fallbacks', () => {
    expect(errorMessage(new HttpErrorResponse({ status: 409, error: { detail: 'Taken.' } }))).toBe(
      'Taken.',
    );
    expect(errorMessage(new HttpErrorResponse({ status: 0 }))).toContain('Cannot reach');
    expect(errorMessage(new HttpErrorResponse({ status: 500, error: null }))).toContain('our side');
    expect(errorMessage(new Error('x'))).toContain('Something went wrong');
  });

  it('gives a support reference on server errors', () => {
    const fromBody = new HttpErrorResponse({
      status: 500,
      error: { detail: 'Something went wrong on our side.', request_id: 'abc123def456' },
    });
    expect(errorMessage(fromBody)).toContain('reference abc123def456');
    const fromHeader = new HttpErrorResponse({
      status: 502,
      error: '<html>Bad gateway</html>',
      headers: new HttpHeaders({ 'X-Request-ID': 'edge-778899' }),
    });
    expect(errorMessage(fromHeader)).toContain('reference edge-778899');
    // Client errors keep the API's own wording.
    const notFound = new HttpErrorResponse({
      status: 404,
      error: { detail: 'Plan not found.' },
      headers: new HttpHeaders({ 'X-Request-ID': 'ignored-1234' }),
    });
    expect(errorMessage(notFound)).toBe('Plan not found.');
  });

  it('collects field errors from `fields` and FastAPI 422 details', () => {
    const err = new HttpErrorResponse({
      status: 422,
      error: {
        detail: [
          { loc: ['body', 'aadhaar'], msg: 'Value error, is not valid', type: 'value_error' },
        ],
        fields: { email: 'Already registered.' },
      },
    });
    expect(fieldErrors(err)).toEqual({ email: 'Already registered.', aadhaar: 'Is not valid.' });
    expect(errorMessage(err)).toBe('Please correct the highlighted fields.');
  });
});
