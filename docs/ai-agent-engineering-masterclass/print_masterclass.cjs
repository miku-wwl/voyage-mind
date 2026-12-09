const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

async function main() {
  const [htmlText, pdfText] = process.argv.slice(2);
  if (!htmlText || !pdfText) {
    throw new Error("Usage: node print_masterclass.cjs <html-file> <pdf-file>");
  }

  const modulePath = process.env.VOYAGEMIND_PLAYWRIGHT_MODULE
    || path.resolve("frontend/node_modules/playwright");
  const { chromium } = require(modulePath);
  const htmlPath = path.resolve(htmlText);
  const pdfPath = path.resolve(pdfText);
  if (!fs.existsSync(htmlPath)) throw new Error("Masterclass HTML is missing.");

  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 1700 }, deviceScaleFactor: 1 });
    await page.goto(pathToFileURL(htmlPath).href, { waitUntil: "load", timeout: 60000 });
    await page.evaluate(() => document.fonts.ready);
    const audit = await page.evaluate(() => {
      const images = [...document.images].map((image) => ({
        src: image.getAttribute("src"),
        loaded: image.complete && image.naturalWidth > 0,
      }));
      return {
        title: document.title,
        chapterHeadings: [...document.querySelectorAll("h1")].length,
        tocLinks: document.querySelectorAll("#TOC a").length,
        imageCount: images.length,
        failedImages: images.filter((item) => !item.loaded).map((item) => item.alt || "unnamed image"),
        horizontalOverflow: document.documentElement.scrollWidth > document.documentElement.clientWidth + 2,
      };
    });
    const failedImages = audit.failedImages;
    if (audit.chapterHeadings < 24 || audit.tocLinks < 24 || audit.imageCount !== 22 || failedImages.length) {
      throw new Error("Masterclass HTML check failed: " + JSON.stringify({ ...audit, failedImages }));
    }

    fs.mkdirSync(path.dirname(pdfPath), { recursive: true });
    await page.pdf({
      path: pdfPath,
      format: "A4",
      printBackground: true,
      preferCSSPageSize: true,
      displayHeaderFooter: true,
      margin: { top: "23mm", right: "18mm", bottom: "22mm", left: "18mm" },
      headerTemplate: "<div style='width:100%;font:8px Arial,sans-serif;color:#718195;padding:0 18mm'>VoyageMind — AI Agent Engineering Masterclass</div>",
      footerTemplate: "<div style='width:100%;text-align:center;font:8px Arial,sans-serif;color:#718195'><span class='pageNumber'></span> / <span class='totalPages'></span></div>",
      outline: true,
    });
    process.stdout.write(JSON.stringify({ ...audit, failedImages, pdfBytes: fs.statSync(pdfPath).size }) + "\n");
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  process.stderr.write(String(error.stack || error) + "\n");
  process.exitCode = 1;
});
