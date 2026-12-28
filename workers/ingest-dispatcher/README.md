# Five-minute ingestion dispatcher

This Worker triggers the existing GitHub Actions workflow every five minutes. It does not connect to Turso and does not contain a token. The hourly GitHub Actions schedule remains as a fallback until this Worker is deployed and verified.

## 1. Create a GitHub token

1. In GitHub, open **Settings → Developer settings → Fine-grained personal access tokens → Generate new token**.
2. Set resource owner to **Zoro-01x**.
3. Under repository access, select **Only select repositories → BusinessNewsApp**.
4. Grant **Repository permissions → Actions: Read and write**. No Contents, Administration, or other permission is needed by this Worker.
5. Generate and copy the token. Do not commit it or paste it into source files.

## 2. Add the token as a Cloudflare Worker secret

From the repository root, with Wrangler authenticated to the intended Cloudflare account:

```powershell
npx wrangler login
npx wrangler secret put GITHUB_TOKEN --config workers/ingest-dispatcher/wrangler.toml
```

Paste the fine-grained token only into Wrangler's hidden secret prompt. This creates an encrypted Worker secret; it is not written to this repository.

## 3. Deploy the Worker

```powershell
npx wrangler deploy --config workers/ingest-dispatcher/wrangler.toml
```

In Cloudflare Dashboard → Workers & Pages → businessnews-ingest-dispatcher → Settings → Triggers, verify the Cron Trigger is `*/5 * * * *`.

## 4. Verify

- Open the Worker Logs and confirm a five-minute scheduled invocation completes.
- In GitHub → BusinessNewsApp → Actions → Scheduled news update, confirm the dispatcher starts a run when none is queued or running.
- Confirm a subsequent tick reports a skip while the prior run is queued or in progress.
- Keep the hourly schedule enabled until this verification is complete. After confirmation, decide separately whether to remove the hourly fallback.

## Security and behavior

- The Worker reads queued and in-progress workflow runs before dispatching.
- If either lookup fails, it fails closed and does not dispatch.
- The dispatch ref is hard-coded to `master` as requested.
- The only credential source is the encrypted `GITHUB_TOKEN` Worker secret.
