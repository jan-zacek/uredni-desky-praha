from edesk.adapters.html import extract_document_urls


def test_extract_document_urls_from_praha_4_detail():
    html = """
    <html>
      <body>
        <a class="navigation" href="/eDeska/eDeskaAktualni.jsp;jsessionid=abc">Aktuální</a>
        <a href="download.jsp?idPriloha=45677">Choceradska_2600.pdf</a>
      </body>
    </html>
    """

    urls = extract_document_urls("https://cztedeskaext.praha4.cz/eDeska/eDeskaDetail.jsp?detailId=23096", html)

    assert urls == ("https://cztedeskaext.praha4.cz/eDeska/download.jsp?idPriloha=45677",)

