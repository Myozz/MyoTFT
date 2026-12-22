export type RiotResponse = { status: number; headers: Headers; json(): Promise<unknown> };
export type FetchLike = (url: string, init?: RequestInit) => Promise<RiotResponse>;

export class SlidingWindowLimiter {
  private readonly hits: number[] = [];
  constructor(private readonly limits: readonly [number, number] = [20, 100]) {}
  async wait(): Promise<void> {
    while (true) {
      const current = Date.now();
      while (this.hits[0] !== undefined && this.hits[0] <= current - 120_000) this.hits.shift();
      const oneSecond = this.hits.filter((t) => t > current - 1_000).length;
      if (oneSecond < this.limits[0] && this.hits.length < this.limits[1]) { this.hits.push(current); return; }
      const waitUntil = oneSecond >= this.limits[0] ? this.hits[Math.max(0, this.hits.length - this.limits[0])]! + 1_000 : this.hits[0]! + 120_000;
      await new Promise((resolve) => setTimeout(resolve, Math.max(1, waitUntil - current)));
    }
  }
}

export async function riotGet(fetcher: FetchLike, url: string, limiter: SlidingWindowLimiter, init: RequestInit = {}): Promise<unknown> {
  for (let attempt = 0; attempt < 3; attempt++) {
    await limiter.wait();
    const response = await fetcher(url, { ...init, headers: { ...init.headers, Accept: "application/json" } });
    if (response.status === 429) {
      const retry = Number(response.headers.get("Retry-After"));
      await new Promise((resolve) => setTimeout(resolve, Number.isFinite(retry) ? Math.max(1, retry * 1000) : 1000));
      continue;
    }
    if (!response.status || response.status >= 400) throw new Error(`Riot request failed: ${response.status}`);
    return response.json();
  }
  throw new Error("Riot request exhausted after 429 responses");
}

export type MatchObservation = { matchId: string; observedAt: string; summonerId: string; rank: "PLATINUM"; queue?: string; patch?: string };
export function dedupe(observations: MatchObservation[], seen: ReadonlySet<string>): MatchObservation[] {
  const next = new Set(seen); const result: MatchObservation[] = [];
  for (const item of observations) if (!next.has(item.matchId)) { next.add(item.matchId); result.push(item); }
  return result;
}
