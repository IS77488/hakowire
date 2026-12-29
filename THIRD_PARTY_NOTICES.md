# Third-Party Notices

This repository includes third-party skill assets redistributed under the MIT License.

## zenstory-ai/oh-story-dsh

- **Source repository**: <https://github.com/zenstory-ai/oh-story-dsh>
- **Commit**: `b920a75afe`
- **License**: MIT License
- **Included paths**:
  - `skills/hakowire/**` (originally located at `skills/ink/**` in earlier `hermes-ink-write` releases; renamed to match the `hakowire` plugin namespace)
- **Removed upstream paths** (trimmed for Hermes Market security & minimal-package compliance):
  - `skills/_reserved/**` (unused non-novel packs: `novel-to-game`, `short-drama`, `video-recap`)
  - `skills/hakowire/browser-cdp/**` (browser login-copying / CDP workflow and helpers)
  - `skills/hakowire/story/scripts/dashboard-server.mjs` and `skills/hakowire/story/assets/**` (standalone unauthenticated local HTTP server)
  - `skills/hakowire/story-long-scan/scripts/*` and `skills/hakowire/story-short-scan/scripts/*` CDP rank scrapers (`cdp-utils.js`, `*-scraper.js`)
- **Modifications**: Directory rename from `skills/ink/` to `skills/hakowire/` to align with the Hakowire plugin namespace, and removal of the paths listed above. Remaining skill content and copyright stay with the upstream author.

### Upstream License Text

```text
MIT License

Copyright (c) 2025 zenstory-ai

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Design Inspiration (No Code Copied)

- **Narcooo/inkos** (AGPL-3.0): Certain writing workflow concepts (post-chapter state tracking, observation-only review output, token estimation approach) inspired parts of Hakowire's workflow. All corresponding code in this repository is implemented independently; a dedicated expression-level comparison audit is tracked separately before making any broader non-infringement statement.
- **redmaplewww/novel-ai-agent** (no license): Used only as a design reference for avoiding destructive full-JSON overwrites and separating hard constraints from background descriptions.
