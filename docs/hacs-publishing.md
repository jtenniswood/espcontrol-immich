# Publishing to the HACS default list

The integration supports HACS custom-repository installation. Inclusion in the default list requires a separate submission to [hacs/default](https://github.com/hacs/default) after the release and validation steps below; adding the validation workflow does not automatically list the integration.

## Repository requirements

- Keep the repository public and active, with issues enabled and a description explaining the integration.
- Keep the owner-approved [MIT licence](../LICENSE) in the root `LICENSE` file. HACS checks GitHub's detected repository licence, so this must also be present on the default branch before that check can pass.
- Keep relevant GitHub topics configured, including `hacs`, `home-assistant`, `custom-component`, `immich`, and `espcontrol`. Topics are repository settings, not files in a release.
- Keep the installation and usage instructions in the root README and linked guides current.
- Ship exactly one integration under `custom_components/immich_frames`, including all its runtime files and the local `brand/icon.png` asset.
- Keep the supplied EspControl icon exports current; see [branding](branding/README.md) for regeneration, Home Assistant version support, and the HACS dashboard icon limitation.
- Maintain the required fields in `custom_components/immich_frames/manifest.json`, including the version, owner, documentation, and issue tracker.
- Keep `hacs.json` at the repository root. HACS installs the `immich_frames.zip` asset attached to each release. The ZIP contains `manifest.json` at its root. HACS offers release versions for installation because the default branch has no release ZIP.

## Validation and release

1. Open a pull request and check **HACS**, **Hassfest**, and the existing test suites. Hassfest also fails on brand image warnings, matching the default-list check. The HACS workflow deliberately has no ignored checks. It runs on pushes, pull requests, published releases, and manual dispatches; it has no scheduled trigger. For the initial licence addition, HACS may continue to report a missing licence until GitHub detects it on the default branch; inspect the individual check results and rerun after merge.
2. Test installation through HACS on a Home Assistant instance, restart, and add a frame using an Immich server. Confirm that its image and controls work. Automated tests use mocked Immich responses and do not replace this installation check.
3. Merge the reviewed changes into `main`. **Immich Frames CI** takes the major and minor version from the integration manifest and uses its workflow run number as the patch. For example, run 315 on the `0.2` series packages `0.2.315` and tags the merge commit `v0.2.315`. Pull requests also build and test a ZIP. Only pushes to `main` publish automatically.
4. Check that the run published both renderer architectures and that the GitHub release contains `immich_frames.zip` and both container provenance files. Rerun failed jobs to retry the same release number.

HACS uses the latest published release when one exists. Fixes that only exist on a branch will not repair an older release used by the default-list validator.

## Submit for inclusion

Once the checks, installation test, and release are complete, the repository owner or a major contributor can submit it:

1. Fork `hacs/default` under a personal account and create a new branch from its `master` branch.
2. Add `jtenniswood/espcontrol-immich` to the `integration` JSON list in alphabetical order, preserving its formatting.
3. Open a pull request, allow maintainer edits, and complete the current template truthfully. Link the passing validation run and release where requested.
4. Address automated checks and maintainer feedback. HACS acceptance is a separate review, and the integration appears in the default list after the submission is merged and the next scan completes.

See the official [general requirements](https://www.hacs.xyz/docs/publish/start/), [integration requirements](https://www.hacs.xyz/docs/publish/integration/), and [default-list submission instructions](https://www.hacs.xyz/docs/publish/include/).
