const statusLine = document.getElementById("status")

try {
    const raw = decodeURIComponent(location.hash.slice(1))
    history.replaceState(null, "", location.pathname)
    const report = JSON.parse(raw)
    if (typeof report.title !== "string" || !Array.isArray(report.sections) || report.sections.length > 60) {
        throw new Error("Неверный документ")
    }
    document.getElementById("title").textContent = report.title
    if (report.format === "view") {
        statusLine.textContent = typeof report.date === "string" ? report.date : ""
        const article = document.querySelector("article")
        for (const section of report.sections) {
            if (typeof section?.title !== "string" || typeof section?.text !== "string") continue
            const heading = document.createElement("h2")
            const text = document.createElement("p")
            heading.textContent = section.title
            text.textContent = section.text
            article.append(heading, text)
        }
        article.hidden = false
    } else {
        if (!["pdf", "docx", "pptx"].includes(report.format)) throw new Error("Неверный формат")
        const form = document.querySelector("form")
        statusLine.textContent = "Формат " + report.format.toUpperCase()
        form.elements.payload.value = raw
        form.querySelector("button").textContent = "Скачать " + report.format.toUpperCase()
        form.hidden = false
    }
} catch {
    statusLine.textContent = "Откройте экспорт заново в SciLog."
}
