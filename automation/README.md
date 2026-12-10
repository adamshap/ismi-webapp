# Automatic BEA updates

The hosted workflow follows the official BEA Personal Income and Outlays iCalendar feed. Eastern-time checks start at 8:31 a.m. on release morning, retry every ten minutes through 9:21 a.m., then hourly at :31 (9:31, 10:31, and so on), including overnight and weekends until the expected release is published. The workflow uses America/New_York scheduling so daylight saving changes are automatic. Only lightweight calendar checks run when the release is not due or is already published. The calendar permits a due release one minute after its official publication time; the former fifteen-minute buffer has been removed. GitHub may delay scheduled starts. If the API still has the prior month or a partial release, it leaves published files untouched and retries at the next check until the expected month is available. Completed releases are skipped, and calendar postponements are picked up automatically. Calendar failures fail closed and retry on the next check; stale calendars are flagged rather than guessed. Manual runs bypass the calendar unless follow_calendar is selected. Unchanged recent data produce no commit. BEA failures are retried; a failed calculation or export never commits a release. GitHub emails workflow failures according to the account's Actions notification settings.

Sources: BEA NIUnderlyingDetail U20404 (monthly price indexes) and U20405 (monthly nominal expenditures), downloaded directly from https://apps.bea.gov/api/. The API key is the encrypted repository secret `BEA_API_KEY`. No credential is stored in source, fixtures or logs. All 130 categories are explicitly mapped in categories.csv. Package tours uses DHOLRG/DHOLRC. Foreign-travel offsets retain the source Stata sign convention.

## Calculation and benchmarks

AR(1), AR(3), AR(12), each with two, three and four consecutive same-sign residuals; six groups and positive, negative and net components. The fitting dates are t-120 through t inclusive, matching the production Stata implementation. Lagged observations preceding that interval remain available to the regression. All residuals in a run use the same reference month's fitted model. Shares use lagged expenditures. Sequential float32 accumulation preserves Stata share precision.

Ordinary updates replace the latest 16 months and preserve earlier observations. September **data** trigger a full historical benchmark, including when the September update was missed and the next available release is October. Model-version changes also require a full rebuild. A checksum detects a manual CSV upload and forces a fresh full rebuild instead of treating that upload as the validated baseline. Manual Actions > Update ISMI from BEA supports validate (no published files changed), update, or benchmark. Full history can be requested explicitly. The initial corrected release rebuilds January 1969 through October 2026.

## Revision corrections

The prior dashboard called the services series non-housing while the upstream construct.do included housing. This implementation excludes shrm, shtm, srdm and shom from BOTH the services numerator and denominator, matching the revised paper's definition. Headline and the other groups retain their definitions.

Annual PCE inflation is now 100*(P[t]/P[t-12]-1). The old download_haver_data.do divided the change by the current price level. This correction affects the optional PCE overlay, not the ISMI's monthly-log-change regressions.

Do not manually overwrite the dashboard with an old Haver export: the original shared Stata scripts still contain these old definitions. The new pipeline replaces that dashboard update route. The shared scripts, research datasets, paper and Overleaf files were not modified by this migration.

## Validation

Before the two corrections, a full BEA rebuild matched all 112,428 published Stata index values (694 months x 162 series) at CSV precision. Public BEA prices and expenditures were checked against the available Haver inputs. After the corrections, an independent Stata 19 run matched 2,916 values at six decimal places AND at three-decimal CSV precision: all 162 series for 18 dates, including the latest 16 months, January 1969 and October 1993. The fixed public BEA fixture and independent Stata output are in tests/fixtures. Neither fixture contains Haver data or API credentials. Only the 27 services columns and pce_yoy change relative to the prior full rebuild.

Run `python -m pip install -r automation/requirements.txt` followed by `python -m unittest discover -s automation/tests -v`. Tests cover unchanged-release no-ops, explicit rebuilds, manual-upload detection, Stata parity, revised group membership and inflation, annual benchmark/catch-up, preserving the baseline, CSV/Excel consistency, incomplete data, and failed-download protection. Every hosted update runs these tests first, including on Linux to check numerical portability.

Exports validate dates, schema, finite values, group denominators, index ranges and positive-minus-negative identities. Both Excel and CSV are prepared before installation; all nine Excel sheets are reopened and checked. Git receives the pair and state in one commit. A concurrent upload causes git push to fail rather than overwrite the other change. Actions artifacts retain candidate downloads and the report for 30 days. Future BEA revisions can legitimately differ from the prior release; fixed-vintage Stata reference tests remain mandatory.

## Other audit findings

The old monthly and benchmark scripts compute diagnostic ptot/ntot counts by dividing the accumulating total by N inside the category loop. That is not the average count intended by the comments. Those diagnostic counts are not exported to this dashboard; the new pipeline does not use them.

The inactive ARIMA(3) branch of construct.do has a `lqui ocal` typo and malformed coefficient macro references; the active monthly workflow sets arima=0 and uses OLS. The unfinished public-data Stata downloader and webpage_update_auto.do are not used. These files were audited as migration inputs, not silently repaired in the shared research folder. This audit covers the dashboard's acquisition, index construction, monthly/benchmark updates and exports; it is not a validation of all manuscript regressions or causal estimates.

## Publication and activation

GitHub Pages uses an Actions deployment. The update workflow explicitly invokes publication after its data commit, because a GITHUB_TOKEN commit does not trigger a second push workflow. Only the dashboard HTML, CSV, Excel, analytics preference page, preview and index alias are published; API code and test fixtures are not copied to the Pages artifact. Website analytics preferences are preserved.

Scheduled calculation is gated by repository variable `BEA_AUTO_UPDATE_ENABLED=true`, enabled only after hosted validation and the initial benchmark succeed. Set it to false to pause automatic updates. The dashboard remains available. The BEA secret can be rotated in repository Settings > Secrets and variables > Actions.

Download timeouts observed during setup came from BEA full-history API requests. Compressed responses and bounded retries resolved them. A temporary BEA outage delays an update; it does not replace the site with incomplete data.

To reproduce the independent Stata check, run `python automation/tests/prepare_stata_reference.py /path/to/scratch`, open Stata in that folder and run `do corrected_check.do`. This requires Stata only for verification, never for hosted updates.

The homepage displays `Last updated` from the official BEA release date, separately from the observation month (`Data through`). The public data-update.json records the reference month, BEA release timestamp, and actual successful dashboard export timestamp. It is committed and published with the CSV and Excel only after successful validation; routine checks do not advance the date. The UI only displays the release date when the metadata matches the loaded CSV month.

## Freshness after uploads

Pages deployment now packages the CSVs, Excel workbook and release metadata as one content-versioned snapshot. The dashboard first checks `data-manifest.json`, then loads files from that snapshot's unique URLs. New uploads and same-month revisions therefore get new file URLs rather than reusing a cached CSV or workbook. Existing root filenames remain available for external links.

An open dashboard checks the small manifest once per minute while visible, when returning to the tab, after browser back/forward restoration, and after reconnecting. It downloads data again only when a new snapshot appears. It preserves the selected series, decomposition and date range, rolls a selected trailing preset forward, and leaves an explicitly historical window in place. Failed, incomplete or older snapshots do not replace the loaded release; checks retry automatically. Excel downloads recheck the current snapshot when clicked.

A new upload still needs its GitHub Pages deployment to finish. The site cannot show an upload before GitHub has published it. The displayed Last updated remains the BEA release date, not the time of a background check.

`node automation/tests/test_data_refresh.js` checks new months, same-month revisions, preserved selections, versioned Excel links, failed/older-release protection and refresh triggers. `python -m unittest discover -s automation/tests -p test_package_site.py` checks immutable snapshot paths and byte preservation. These run during Pages publishing as well as the release-update checks.

## Automatic sharing images

Every Pages publication generates a new 1200 × 630 chart preview from the exact
staged data snapshot. This covers manual CSV uploads, ordinary BEA updates, and
September benchmarks through the shared `deploy-pages.yml` workflow. The public
HTML and index alias point to an immutable `preview-<image-hash>.png`; the legacy
`preview.png` URL also serves the latest rendered image. The visible dashboard,
PNG downloads, and sharing-button behavior are unchanged.

The chart is rendered by its own dashboard code with the approved chart-only
layout, five-year range, title, colors, and date caption. The caption reads the
actual CSV/chart month, including uploads with old `data-update.json` metadata.
Pinned Chart.js, date adapter, and Chromium dependencies render locally on the
GitHub runner, with analytics and external requests blocked. No BEA key is used
by this image-generation step.

Before publication, disposable new-month and same-month-revision fixtures verify
that dates, PNG bytes, and image URLs refresh. Synthetic data stays outside the
published site. Pages publication retries transient GitHub artifact-indexing failures after 15
and 30 seconds. Rendering/validation failure stops publication rather than
publishing a stale preview with newer data. Rerun Publish website after resolving
a failed run. The `dashboard-sharing-preview` artifact stores the real preview,
`preview-release.json`, and integration-test evidence for 30 days.

The generated release metadata is also public at `preview-release.json`. Images
update automatically on the hosting side; LinkedIn controls its own cache and
may keep old images on existing posts. Its Post Inspector can refresh a URL for
future shares without posting anything.

## CPI ISMI

`automation/cpi_basket.json` defines the fixed, non-overlapping CPI-U basket
with 114 headline and 54 core categories. It records the BLS price series'
seasonal treatment and historical December relative importance weights. The
updater checks new December weights against the selected parents, price-updates
them to the preceding month, and requires 99% basket coverage. The rolling
models use published seasonally adjusted prices where selected and calendar
month controls otherwise.

`update-cpi-ismi.yml` uses the dashboard's established schedule while checking
the BLS calendar independently of BEA. It retries
throughout the day until it can publish both baseline CPI readings. If the
calendar is unavailable or has rolled over, it checks the published headline
CPI series directly. The updater preserves the existing versioned Pages data
if an input is missing or fails validation. To recalculate a month without
publishing, dispatch the workflow with the reference month in `validate_month`.
The same schedule retries Pages publication if the committed CPI month is
ahead of the deployed snapshot.

The January 2010–April 2018 history uses the approved 104-category headline
and 52-category core baskets. `automation/cpi_history_weights.csv` records the
archived December weights and seasonal treatment. Run
`python automation/backfill_cpi.py` to reproduce that fixed history from BLS
data. The backfill retains the published observations from May 2018 onward
and records the basket change in the same versioned CPI snapshot.

Goods and services share the same monthly refresh. The two sector baskets and
December weights are recorded in `automation/cpi_sector_baskets.json`. The
updater checks annual sums against BLS commodities and services totals and
publishes the new month only after all four baseline CPI readings pass the
coverage check. Household operations prices are reconstructed where BLS does
not release a standalone reading. `python automation/backfill_cpi_sectors.py`
reproduces the goods and services history from January 2010.
