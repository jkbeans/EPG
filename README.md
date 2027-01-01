# EPG feeds

Current feeds are published as GitHub Release assets on the fixed `latest` tag. Each daily workflow run replaces those assets in place, so the download URLs stay the same.

- Combined gzip: [strong.xml.gz](https://github.com/jkbeans/EPG/releases/download/latest/strong.xml.gz)
- Combined XML: [strong.xml](https://github.com/jkbeans/EPG/releases/download/latest/strong.xml)
- EU source: [eu-8k-epg.gz](https://github.com/jkbeans/EPG/releases/download/latest/eu-8k-epg.gz)
- US/world source: [us-world-8k-epg.gz](https://github.com/jkbeans/EPG/releases/download/latest/us-world-8k-epg.gz)

The same files are also available through GitHub's latest-release URLs:

- https://github.com/jkbeans/EPG/releases/latest/download/strong.xml.gz
- https://github.com/jkbeans/EPG/releases/latest/download/strong.xml
- https://github.com/jkbeans/EPG/releases/latest/download/eu-8k-epg.gz
- https://github.com/jkbeans/EPG/releases/latest/download/us-world-8k-epg.gz

The gzip and XML files previously committed in this repository are a frozen snapshot and are no longer updated. Use the release URLs above for current listings.

The daily workflow validates gzip and XMLTV before publication, then uploads the combined feed and each source feed as release assets. Release assets can be up to 2 GiB, so the feeds are no longer truncated or rejected at GitHub's 100 MB committed-file limit.

Before replacing the live `latest` assets, the workflow copies the current files to the `latest-previous` prerelease. New files are uploaded under temporary names and promoted only after every upload succeeds. If publication fails, the previous assets are restored under their original names.
