import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';

interface Put {
  method: string;
  url: string;
  headers: Record<string, string>;
  body: Blob;
}

/** What the fake server does with a chunk: a status (and body), or drop it. */
type Outcome = {status: number; body?: string} | 'offline';

// openapi-fetch captures fetch and Request when the client module loads, so
// the fakes go in before the import. Requests use relative URLs, which Node
// only accepts with a base.
const net = vi.hoisted(() => {
  const state = {
    puts: [] as Put[],
    respond: (() => ({status: 200})) as (put: Put) => Outcome,
    fetch: vi.fn<(request: Request) => Promise<Response>>(),
  };

  class FakeXhr {
    status = 0;
    responseText = '';
    upload: {onprogress: ((e: ProgressEvent) => void) | null} = {
      onprogress: null,
    };
    onload: (() => void) | null = null;
    onerror: (() => void) | null = null;
    private put: Put = {method: '', url: '', headers: {}, body: new Blob()};

    open(method: string, url: string) {
      this.put = {...this.put, method, url};
    }

    setRequestHeader(name: string, value: string) {
      this.put.headers[name] = value;
    }

    send(body: Blob) {
      const put = {...this.put, body};
      state.puts.push(put);
      const outcome = state.respond(put);
      // Answer asynchronously, like a real request.
      void Promise.resolve().then(() => {
        if (outcome === 'offline') {
          this.onerror?.();
          return;
        }
        this.upload.onprogress?.({
          lengthComputable: true,
          loaded: body.size,
        } as ProgressEvent);
        this.status = outcome.status;
        this.responseText = outcome.body ?? '';
        this.onload?.();
      });
    }
  }

  class RelativeRequest extends Request {
    constructor(input: RequestInfo | URL, init?: RequestInit) {
      super(
        typeof input === 'string' ? new URL(input, 'http://yatta.test') : input,
        init,
      );
    }
  }

  vi.stubGlobal('XMLHttpRequest', FakeXhr);
  vi.stubGlobal('Request', RelativeRequest);
  vi.stubGlobal('fetch', state.fetch);
  return state;
});

import {call, uploadFile} from './client';

const MB = 1024 * 1024;

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {'Content-Type': 'application/json'},
  });
}

/** Serves the upload API: start a ticket, then finish it. */
function serveUploads(chunkLimit: number) {
  net.fetch.mockImplementation(async request => {
    const {pathname} = new URL(request.url);
    if (pathname === '/api/v1/uploads') {
      return json({id: 'u1', chunk_limit: chunkLimit});
    }
    if (pathname === '/api/v1/uploads/u1/finish') {
      return json({id: 'u1', kind: 'audio', name: 'take.wav', size: 10});
    }
    return json({detail: 'not found'}, 404);
  });
}

function requestedPaths() {
  return net.fetch.mock.calls.map(([request]) => new URL(request.url).pathname);
}

/**
 * Lets pending promise callbacks run without moving the fake clock: the
 * async advance yields to the real event loop first.
 */
function settle() {
  return vi.advanceTimersByTimeAsync(0);
}

beforeEach(() => {
  net.puts = [];
  net.respond = () => ({status: 200});
  net.fetch.mockReset();
});

describe('uploadFile', () => {
  it('sends the file in chunks no larger than the server allows', async () => {
    serveUploads(4);
    const file = new File(['abcdefghij'], 'take.wav');
    const progress: number[] = [];

    const upload = await uploadFile(file, 'audio', f => progress.push(f));

    expect(upload.id).toBe('u1');
    expect(requestedPaths()).toEqual([
      '/api/v1/uploads',
      '/api/v1/uploads/u1/finish',
    ]);
    expect(await net.fetch.mock.calls[0][0].json()).toEqual({
      kind: 'audio',
      name: 'take.wav',
      size: 10,
    });
    expect(net.puts.map(p => [p.method, p.url])).toEqual([
      ['PUT', '/api/v1/uploads/u1?offset=0'],
      ['PUT', '/api/v1/uploads/u1?offset=4'],
      ['PUT', '/api/v1/uploads/u1?offset=8'],
    ]);
    expect(await Promise.all(net.puts.map(p => p.body.text()))).toEqual([
      'abcd',
      'efgh',
      'ij',
    ]);
    expect(net.puts.every(p => p.headers['X-Yatta'] === '1')).toBe(true);
    expect(progress).toEqual([0.4, 0.8, 1]);
  });

  it('caps chunks at 32 MB however much the server allows', async () => {
    serveUploads(100 * MB);
    const file = new File([new Uint8Array(33 * MB)], 'clip.mov');

    await uploadFile(file, 'video');

    expect(net.puts.map(p => [p.url, p.body.size])).toEqual([
      ['/api/v1/uploads/u1?offset=0', 32 * MB],
      [`/api/v1/uploads/u1?offset=${32 * MB}`, MB],
    ]);
  });

  it('names an unnamed file after its kind', async () => {
    serveUploads(4);

    await uploadFile(new File(['abc'], ''), 'background');

    expect(await net.fetch.mock.calls[0][0].json()).toMatchObject({
      name: 'background',
    });
  });

  describe('when a chunk fails', () => {
    beforeEach(() => {
      vi.useFakeTimers({toFake: ['setTimeout', 'clearTimeout']});
    });
    afterEach(() => {
      vi.useRealTimers();
    });

    it('retries it after 1.5 s, then 3 s', async () => {
      serveUploads(4);
      const outcomes: Outcome[] = ['offline', {status: 502}, {status: 200}];
      net.respond = () => outcomes.shift() ?? {status: 200};

      const upload = uploadFile(new File(['abc'], 'take.wav'), 'audio');
      await settle();
      expect(net.puts).toHaveLength(1);

      await vi.advanceTimersByTimeAsync(1499);
      expect(net.puts).toHaveLength(1);
      await vi.advanceTimersByTimeAsync(1);
      await settle();
      expect(net.puts).toHaveLength(2);

      await vi.advanceTimersByTimeAsync(2999);
      expect(net.puts).toHaveLength(2);
      await vi.advanceTimersByTimeAsync(1);
      await expect(upload).resolves.toMatchObject({id: 'u1'});
      expect(net.puts.map(p => p.url)).toEqual(
        Array(3).fill('/api/v1/uploads/u1?offset=0'),
      );
    });

    it('gives up after four attempts with the reason', async () => {
      serveUploads(4);
      net.respond = () => ({status: 507, body: '{"detail":"Disk full"}'});

      const upload = uploadFile(new File(['abc'], 'take.wav'), 'audio');
      const failed = expect(upload).rejects.toThrow('Upload failed: Disk full');
      await vi.advanceTimersByTimeAsync(1500 + 3000 + 4500);
      await failed;

      expect(net.puts).toHaveLength(4);
      expect(requestedPaths()).toEqual(['/api/v1/uploads']);
    });

    it('reports the status when the error has no message', async () => {
      serveUploads(4);
      net.respond = () => ({status: 502, body: '<html>Bad gateway</html>'});

      const upload = uploadFile(new File(['abc'], 'take.wav'), 'audio');
      const failed = expect(upload).rejects.toThrow('Upload failed: HTTP 502');
      await vi.advanceTimersByTimeAsync(9000);
      await failed;
    });

    it('reports a dropped connection', async () => {
      serveUploads(4);
      net.respond = () => 'offline';

      const upload = uploadFile(new File(['abc'], 'take.wav'), 'audio');
      const failed = expect(upload).rejects.toThrow(
        'Upload failed: connection lost',
      );
      await vi.advanceTimersByTimeAsync(9000);
      await failed;
    });
  });
});

describe('call', () => {
  it('returns the data of a successful response', async () => {
    const result = call(
      Promise.resolve({data: {ok: 1}, response: new Response(null)}),
    );
    await expect(result).resolves.toEqual({ok: 1});
  });

  it("throws the server's detail message", async () => {
    const result = call(
      Promise.resolve({
        error: {detail: 'Voice not found'},
        response: new Response(null, {status: 404}),
      }),
    );
    await expect(result).rejects.toThrow('Voice not found');
  });

  it('falls back to the HTTP status', async () => {
    const result = call(
      Promise.resolve({
        error: {detail: [{msg: 'field required'}]},
        response: new Response(null, {
          status: 422,
          statusText: 'Unprocessable Entity',
        }),
      }),
    );
    await expect(result).rejects.toThrow('422 Unprocessable Entity');
  });
});
