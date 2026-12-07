const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

async function main() {
  const [htmlPathText, pdfPathText] = process.argv.slice(2);
  if (!htmlPathText || !pdfPathText) {
    throw new Error("Usage: node print_textbook.cjs <html-file> <pdf-file>");
  }
  const playwrightPath = process.env.VOYAGEMIND_PLAYWRIGHT_MODULE;
  if (!playwrightPath) throw new Error("Set the local Playwright module path for PDF rendering.");
  const { chromium } = require(playwrightPath);
  const htmlPath = path.resolve(htmlPathText);
  const pdfPath = path.resolve(pdfPathText);
  if (!fs.existsSync(htmlPath)) throw new Error(`Book HTML was not found: ${htmlPath}`);
  fs.mkdirSync(path.dirname(pdfPath), { recursive: true });

  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 1700 }, deviceScaleFactor: 1 });
    await page.goto(pathToFileURL(htmlPath).href, { waitUntil: "load", timeout: 30000 });
    await page.evaluate(() => document.fonts.ready);
    const visualReadiness = await page.evaluate(() => ({
      title: document.title,
      chapterHeadings: document.querySelectorAll("h1").length,
      tocLinks: document.querySelectorAll("#TOC a").length,
      images: [...document.images].map((image) => ({
        src: image.getAttribute("src"),
        loaded: image.complete && image.naturalWidth > 0,
      })),
    }));
    const failedImages = visualReadiness.images.filter((image) => !image.loaded);
    if (visualReadiness.chapterHeadings < 20 || visualReadiness.tocLinks < 20 || failedImages.length) {
      throw new Error(`Book HTML is incomplete: ${JSON.stringify({ ...visualReadiness, failedImages })}`);
    }
    await page.pdf({
      path: pdfPath,
      format: "A4",
      printBackground: true,
      preferCSSPageSize: true,
      displayHeaderFooter: true,
      margin: { top: "23mm", right: "18mm", bottom: "22mm", left: "18mm" },
      headerTemplate: "<div style='width:100%;font:8px Arial,sans-serif;color:#718195;padding:0 18mm'>VoyageMind — AI Agent Engineering</div>",
      footerTemplate: "<div style='width:100%;text-align:center;font:8px Arial,sans-serif;color:#718195'><span class='pageNumber'></span> / <span class='totalPages'></span></div>",
      outline: true,
    });
    process.stdout.write(JSON.stringify({ ...visualReadiness, pdf_bytes: fs.statSync(pdfPath).size }) + "\n");
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exitCode = 1;
});
