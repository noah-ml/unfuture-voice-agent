/**
 * Cloudflare entry point for Mila (D52). The Python app is unchanged; this file only gets requests to it.
 *
 *   visitor ──https/wss──▶ Worker (default export, runs in the Cloudflare data center nearest the visitor)
 *                            │  every request goes to ONE Durable Object, always the same name
 *                            ▼
 *                         MilaContainer (Durable Object, lives in Western Europe)
 *                            │  starts the Docker container on demand, passes the secrets in as
 *                            │  environment variables, forwards requests + the call WebSocket to port 8080
 *                            ▼
 *                         container: uvicorn + FastAPI (our Dockerfile) ──▶ Deepgram, Claude, ElevenLabs, D1
 *
 * No request for SLEEP_AFTER_MS -> the container is stopped (costs nothing) and its disk is wiped.
 * The next visitor wakes it up again (cold start: a few seconds, while the login page loads).
 */
import { DurableObject } from "cloudflare:workers";

const PORT = 8080;                       // uvicorn listens here (Dockerfile CMD)
const SLEEP_AFTER_MS = 10 * 60 * 1000;   // 10 minutes without requests -> container sleeps
const HEALTH_TRIES = 150;                // x 200 ms = wait up to 30 s for the app to start

// Passed into the container as environment variables. Secrets (npx wrangler secret put NAME) and
// "vars" in wrangler.jsonc both arrive in `env` under their name.
const CONTAINER_ENV = [
  "ANTHROPIC_API_KEY", "DEEPGRAM_API_KEY", "ELEVENLABS_API_KEY",   // AI providers
  "APP_PASSWORD", "SESSION_SECRET",                                // password gate (D53)
  "STORAGE_BACKEND", "D1_ACCOUNT_ID", "D1_DATABASE_ID", "D1_API_TOKEN", // call history in D1
  "MAX_CONCURRENT_CALLS", "DAILY_BUDGET_USD", "MAX_CALL_MINUTES",  // cost limits (D53)
] as const;

interface Env extends Record<(typeof CONTAINER_ENV)[number], string> {
  MILA: DurableObjectNamespace<MilaContainer>;
  REGION_HINT: DurableObjectLocationHint;   // where the Durable Object (and so the container) should live
}

export class MilaContainer extends DurableObject<Env> {
  private starting: Promise<void> | undefined;   // shared by requests arriving during the start
  private ready = false;                          // /health answered since the container started

  constructor(ctx: DurableObjectState, env: Env) {
    super(ctx, env);
    const container = ctx.container;
    // The Durable Object itself may restart while the container keeps running: re-arm the sleep timer.
    if (container?.running) void ctx.blockConcurrencyWhile(() => container.setInactivityTimeout(SLEEP_AFTER_MS));
  }

  async fetch(request: Request): Promise<Response> {
    const container = this.ctx.container!;
    if (!container.running) this.ready = false;
    if (!this.ready) {
      this.starting ??= this.startAndWait().finally(() => { this.starting = undefined; });
      try {
        await this.starting;
      } catch (err) {
        console.error("container start failed", err);
        return new Response("Mila startet gerade nicht. Bitte in einer Minute neu laden.", { status: 503 });
      }
    }
    // Same request, new address: http://container/<path>. The app learns the real scheme + host from headers.
    const original = new URL(request.url);
    const url = new URL(request.url);
    url.protocol = "http:";
    url.host = "container";
    const forwarded = new Request(url, request);
    forwarded.headers.delete("host");
    forwarded.headers.set("x-forwarded-proto", original.protocol.replace(":", ""));
    forwarded.headers.set("x-forwarded-host", original.host);
    // Return the container's answer as it is: this keeps a WebSocket upgrade working.
    return container.getTcpPort(PORT).fetch(forwarded);
  }

  private async startAndWait(): Promise<void> {
    const container = this.ctx.container!;
    if (!container.running) {
      const env: Record<string, string> = {};
      for (const name of CONTAINER_ENV) if (this.env[name]) env[name] = this.env[name];
      container.start({
        image: container.images.base,   // built from ../Dockerfile by wrangler deploy
        instance: "standard-1",         // 1/2 vCPU, 4 GiB: "lite" (1/16 vCPU) would slow down every answer
        enableInternet: true,           // the app must reach Deepgram, Anthropic, ElevenLabs and D1
        env,
      });
      container.monitor().then(
        () => console.log("container stopped"),
        (err) => console.error("container crashed", err),
      );
    }
    await container.setInactivityTimeout(SLEEP_AFTER_MS);
    // start() returns before the app is ready: ask /health until it answers.
    for (let i = 0; i < HEALTH_TRIES; i++) {
      try {
        const res = await container.getTcpPort(PORT).fetch("http://container/health", { signal: AbortSignal.timeout(1000) });
        await res.body?.cancel();
        if (res.ok) {
          this.ready = true;
          return;
        }
      } catch {
        // not listening yet
      }
      await scheduler.wait(200);
    }
    throw new Error(`container did not answer /health within ${(HEALTH_TRIES * 0.2).toFixed(0)} s`);
  }
}

export default {
  fetch(request, env) {
    // One container for everybody: the same name always reaches the same Durable Object.
    // The region is part of the name because a location hint only counts when the object is first created.
    const region = env.REGION_HINT || "weur";
    return env.MILA.getByName(`mila-${region}`, { locationHint: region }).fetch(request);
  },
} satisfies ExportedHandler<Env>;
