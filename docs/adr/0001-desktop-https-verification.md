# 0001. Accept invalid HTTPS certificates in the desktop downloader

**Status** Accepted

**Date** 2026-12-10

## Context

Some public video pages and media endpoints use certificates that fail chain or hostname verification. A verified HTTPS connection rejects those sources. Saving media from such sources is a desktop compatibility requirement.

## Decision

The desktop downloader disables certificate-chain and hostname verification for HTTPS page inspection and media transfers. This applies to its HTTP transport, yt-dlp and Chromium discovery. The standalone crawler library verifies certificate chains and hostnames by default.

The desktop still accepts only public HTTP(S) destinations. Its transport and authenticated fallback proxy validate destination addresses. Redirects remain subject to the public-destination rules, including rejection of HTTPS-to-HTTP downgrades in the direct transport.

## Consequences

The desktop accepts media from endpoints with invalid server certificates. It cannot authenticate the HTTPS server in this mode. An interceptor who can modify the connection can substitute page content, media manifests, or downloads.

The [downloader guide](../skyte-video-downloader/guide.md#discovery-and-transfers) documents this behavior for source and packaged builds. Verification covers [desktop certificate compatibility](../../tests/video_downloader/engine/extractors/test_player_frame.py), [the crawler's verified TLS default](../../tests/crawler/test_crawler.py), and [fallback destination checks](../../tests/video_downloader/engine/extractors/test_browser_source.py).
