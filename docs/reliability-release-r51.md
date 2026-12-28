# EngBot reliability release

Apply the additive translation lease migration before deploying the r51 or r52 frontend. A signed-in cloud translation uses the new database functions to acquire the book and acknowledge each chapter. Existing r50 browser sessions do not use these functions. Include them in upgrade tests before opening the new release to concurrent jobs.

## Release order

1. Back up PostgreSQL, the private object buckets and the runtime training files. Restore into isolated staging and compare counts and metadata. Use synthetic books for the tests.
2. Apply `lovable-app/supabase/external/012_translation_leases.sql` to staging. The fresh Oracle bootstrap includes the same migration. Verify two different accounts, a competing session for one account, a stale lease holder and a source edit during translation.
3. Release the backend with one worker and verify `/api/health` and `/api/ready`. Compare the live site configuration with `deploy/oracle/nginx.conf`, then test this app's Nginx site and large chapter responses in staging.
4. Verify cloud and bundled packs in each language with a signed-in staging account. The client falls back to a valid bundled pack if the cloud payload is empty. An explicit disabled pack still disables rules for its language.
5. Exercise an interrupted 118-chapter run across two browser sessions. After failed chapter writes and a reload, resume the job and compare every saved chapter in the source book and edition. Verify an account switch, offline restart, versioned reader progress, and the last chapter succeeding while an earlier write remains pending.
6. Deploy the tested Pages artifact after the preceding checks. Monitor failed writes, leases, readiness and stale jobs before expanding usage.

## Runtime files

Set `ENGBOT_TRAINING_STATE_DIR` to an app-owned directory outside the checkout after copying the verified training key, session and iteration files. Set `ENGBOT_EMBEDDING_INDEX_PATH` to the copied index path. The reviewed rule packs and benchmarks remain in the repository. Preserve the prior files through staging verification and use the same backup process when changing storage. Legacy ownerless PDF and audio records require an explicit ownership migration before serving them to users.

## Rollback

Revert the app artifacts with the additive migration still installed. Keep the pending browser mutations and existing data intact. Resume affected work from r51 or later after recovery, since r50 predates the durable chapter journal. Review server jobs marked running before altering their status. Keep one worker until multi-process job and event recovery are verified.

## Verification boundaries

The checked-in CI workflow runs the discovered offline suites, the SQL migration fixture and the Redis contention check. The SQL fixture was also executed locally with PGlite. Promotion still needs an authenticated staging run with PostgREST and two browsers, a production-equivalent restore, physical mobile playback, provider latency measurements and held-out Georgian/English quality review. The broader import-resume and shared multi-worker job queue projects are separate from this release.

## r52 translation and media checks

- Check that a clean Georgian or English page uses one local OCR pass, while a dense page with only a recognized heading goes to review or vision. Try a bright page with a small caption and a dark unreadable page.
- Import a mixed PDF and check the page numbers listed for review. Compare both the retained text layer and OCR result against the source image.
- Run an English-to-Georgian and a Georgian-to-English passage with negation, years and short paragraphs. Confirm that a merged batch cannot finish when recovery fails and compare provider counts under the same settings.
- Run a short speech fixture with repeated words and a 56-second recording. Review uncertainty markers after Gemini and check the length error on the Google Speech fallback.
- The automated media tests use synthetic images and mocked providers. Measure actual character and word error rates and provider latency on staging before claiming production gains.
