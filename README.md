# EPG feeds

The current feeds remain at their original URLs:

- [eu-8k-epg.gz](https://raw.githubusercontent.com/SubTek/EPG/main/eu-8k-epg.gz)
- [us-world-8k-epg.gz](https://raw.githubusercontent.com/SubTek/EPG/main/us-world-8k-epg.gz)
- [strong.xml.gz](https://raw.githubusercontent.com/SubTek/EPG/main/strong.xml.gz)

The previous published output is available under [previous/](previous/), using the same filenames.

Only the current and previous feed outputs are retained. The daily workflow validates gzip and XMLTV before publication, then replaces main with a single snapshot commit to prevent generated feed history from accumulating. Unchanged feed contents do not rotate the previous output.
