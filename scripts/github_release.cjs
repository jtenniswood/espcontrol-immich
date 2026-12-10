// Used by the release workflow before pushing images and again before publishing.
const fs = require('node:fs');
const path = require('node:path');

async function checkTarget(github, context) {
  const repo = context.repo;
  const tag = process.env.RELEASE_TAG;
  const ref = await github.rest.git.getRef({ ...repo, ref: `tags/${tag}` }).catch(error => {
    if (error.status !== 404) throw error;
    return null;
  });
  if (ref) {
    let object = ref.data.object;
    while (object.type === 'tag') {
      const { data } = await github.rest.git.getTag({ ...repo, tag_sha: object.sha });
      object = data.object;
    }
    if (object.type !== 'commit' || object.sha !== context.sha) {
      throw new Error(`Tag ${tag} already points to a different commit`);
    }
  }

  // A draft can reserve the name before its Git tag exists.
  const { repository } = await github.graphql(
    `query($owner: String!, $repo: String!, $tag: String!) {
      repository(owner: $owner, name: $repo) { release(tagName: $tag) { databaseId } }
    }`,
    { ...repo, tag },
  );
  if (!repository.release) return null;
  const { data } = await github.rest.repos.getRelease({
    ...repo, release_id: repository.release.databaseId,
  });
  if (data.draft && data.target_commitish !== context.sha) {
    throw new Error(`Draft release ${tag} targets a different commit`);
  }
  if (!data.draft && !ref) {
    throw new Error(`Published release ${tag} has no Git tag`);
  }
  return data;
}

async function publishRelease(github, context) {
  const tag = process.env.RELEASE_TAG;
  const repo = context.repo;
  let release = await checkTarget(github, context);
  if (!release) {
    const { data } = await github.rest.repos.createRelease({
      ...repo, tag_name: tag, name: tag, target_commitish: context.sha,
      generate_release_notes: true, draft: true,
    });
    release = data;
  } else if (!release.draft) {
    return;
  }

  const root = process.env.RUNNER_TEMP;
  const filename = process.env.HACS_FILENAME;
  const assets = [
    [filename, path.join(root, 'hacs', filename)],
    ...['amd64', 'arm64'].map(arch => [
      `container-${arch}-provenance.json`, path.join(root, 'published', `published-${arch}`, 'image.json'),
    ]),
  ];
  for (const [name, file] of assets) {
    const existing = release.assets.find(asset => asset.name === name);
    if (existing) {
      await github.rest.repos.deleteReleaseAsset({ ...repo, asset_id: existing.id });
    }
    await github.rest.repos.uploadReleaseAsset({
      ...repo, release_id: release.id, name, data: fs.readFileSync(file),
    });
  }
  await github.rest.repos.updateRelease({
    ...repo, release_id: release.id, draft: false, make_latest: 'legacy',
  });
}

module.exports = { checkTarget, publishRelease };
