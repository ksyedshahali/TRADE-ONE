import http from "k6/http";
import { check, group, sleep } from "k6";
import exec from "k6/execution";
import { Rate, Trend } from "k6/metrics";

const BASE_URL = (__ENV.BASE_URL || "https://www.1tradeone.com").replace(/\/+$/, "");
const IS_DRY_RUN = (__ENV.DRY_RUN || "").toLowerCase() === "true" || __ENV.DRY_RUN === "1";

// Per-stage metrics matching the Stage 8 scorecard (10 / 25 / 50 VUs)
const lat10 = new Trend("stage_10vu_duration", true);
const lat25 = new Trend("stage_25vu_duration", true);
const lat50 = new Trend("stage_50vu_duration", true);
const err10 = new Rate("stage_10vu_error_rate");
const err25 = new Rate("stage_25vu_error_rate");
const err50 = new Rate("stage_50vu_error_rate");

export const options = IS_DRY_RUN
  ? {
      setupTimeout: "90s",
      vus: 1,
      duration: "10s",
      thresholds: {
        http_req_failed: ["rate==0"],
        checks: ["rate==1"],
      },
    }
  : {
      setupTimeout: "90s",
      stages: [
        // Stage 1: ramp to 10 VUs and hold
        { duration: "20s", target: 10 },
        { duration: "70s", target: 10 },
        // Stage 2: ramp to 25 VUs and hold
        { duration: "20s", target: 25 },
        { duration: "70s", target: 25 },
        // Stage 3: ramp to 50 VUs and hold
        { duration: "20s", target: 50 },
        { duration: "80s", target: 50 },
        // Ramp down
        { duration: "20s", target: 0 },
      ],
      thresholds: {
        http_req_failed: ["rate<0.01"],
        http_req_duration: ["p(50)<150", "p(95)<500"],
        checks: ["rate>0.99"],
      },
    };

function discoverAssets(htmlBody) {
  const assets = [];
  const seen = new Set();
  const re = /(?:src|href)=["'](\/assets\/[^"']+\.(?:js|css))["']/g;
  let match;
  while ((match = re.exec(htmlBody)) !== null) {
    if (!seen.has(match[1])) {
      seen.add(match[1]);
      assets.push(match[1]);
    }
  }
  return assets;
}

function recordStageSample(res) {
  const elapsedMs = exec.instance.currentTestRunDuration;
  const failed = res.status < 200 || res.status >= 400;
  if (elapsedMs < 90000) {
    lat10.add(res.timings.duration);
    err10.add(failed);
  } else if (elapsedMs < 180000) {
    lat25.add(res.timings.duration);
    err25.add(failed);
  } else if (elapsedMs < 280000) {
    lat50.add(res.timings.duration);
    err50.add(failed);
  }
}

export function setup() {
  const homeRes = http.get(`${BASE_URL}/`, { tags: { route: "public_home" } });
  if (homeRes.status !== 200) {
    throw new Error(`Setup failed: GET ${BASE_URL}/ returned HTTP ${homeRes.status}`);
  }
  const assets = discoverAssets(homeRes.body || "");

  // Never call /api/auth inside the VU loop (Stage 5 Cloudflare rate limit).
  // Optionally supply K6_JWT directly or K6_USERNAME + K6_PASSWORD for one-time setup login.
  let authToken = (__ENV.K6_JWT || "").trim();
  if (!authToken && __ENV.K6_USERNAME && __ENV.K6_PASSWORD) {
    const loginRes = http.post(
      `${BASE_URL}/api/auth/token`,
      {
        username: __ENV.K6_USERNAME,
        password: __ENV.K6_PASSWORD,
      },
      { tags: { route: "setup_auth_once" } }
    );
    if (loginRes.status !== 200) {
      throw new Error(`Setup login failed: HTTP ${loginRes.status} - ${loginRes.body}`);
    }
    authToken = loginRes.json("access_token") || "";
  }

  // Warm cached backend routes once in setup when a JWT is provided
  if (authToken) {
    const headers = { Authorization: `Bearer ${authToken}` };
    const warmSearch = http.get(`${BASE_URL}/api/market/search?q=AAPL&market=US`, {
      headers,
      tags: { route: "setup_warm_search" },
    });
    if (warmSearch.status !== 200) {
      throw new Error(`Setup warm search failed: HTTP ${warmSearch.status} - ${warmSearch.body}`);
    }
    const warmHist = http.get(
      `${BASE_URL}/api/market/historical/AAPL?market=US&interval=1d&start_date=2025-01-01&end_date=2025-12-31`,
      { headers, tags: { route: "setup_warm_historical" } }
    );
    if (warmHist.status !== 200) {
      throw new Error(`Setup warm historical failed: HTTP ${warmHist.status} - ${warmHist.body}`);
    }
  } else {
    console.log(
      "K6_JWT / K6_USERNAME not set: running public/edge SPA & static bundle routes only (set K6_JWT to also load-test cached /api/market/* routes)."
    );
  }

  return { assets, authToken };
}

export default function (data) {
  group("public_spa_routes", () => {
    const homeRes = http.get(`${BASE_URL}/`, { tags: { route: "public_home" } });
    check(homeRes, { "GET / -> 200": (r) => r.status === 200 });
    recordStageSample(homeRes);

    const loginViewRes = http.get(`${BASE_URL}/login`, { tags: { route: "public_login_spa" } });
    check(loginViewRes, { "GET /login -> 200": (r) => r.status === 200 });
    recordStageSample(loginViewRes);

    for (const assetPath of data.assets) {
      const assetRes = http.get(`${BASE_URL}${assetPath}`, { tags: { route: "public_static_asset" } });
      check(assetRes, { [`GET ${assetPath} -> 200`]: (r) => r.status === 200 });
      recordStageSample(assetRes);
    }
  });

  if (data.authToken) {
    group("cached_api_routes", () => {
      const headers = { Authorization: `Bearer ${data.authToken}` };

      const searchRes = http.get(`${BASE_URL}/api/market/search?q=AAPL&market=US`, {
        headers,
        tags: { route: "api_market_search_cached" },
      });
      check(searchRes, { "GET /api/market/search -> 200": (r) => r.status === 200 });
      recordStageSample(searchRes);

      const histRes = http.get(
        `${BASE_URL}/api/market/historical/AAPL?market=US&interval=1d&start_date=2025-01-01&end_date=2025-12-31`,
        { headers, tags: { route: "api_market_historical_cached" } }
      );
      check(histRes, { "GET /api/market/historical -> 200": (r) => r.status === 200 });
      recordStageSample(histRes);

      const stratRes = http.get(`${BASE_URL}/api/strategies`, {
        headers,
        tags: { route: "api_strategies" },
      });
      check(stratRes, { "GET /api/strategies -> 200": (r) => r.status === 200 });
      recordStageSample(stratRes);
    });
  }

  sleep(0.5);
}
