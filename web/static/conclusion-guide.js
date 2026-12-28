// The article and every template remain available without JavaScript.
(() => {
    const photo = document.querySelector('[data-guide-photo]');
    if (!photo) return;
    const goal = name => window.bnGoal?.(name, { guide: photo.dataset.guidePhoto });
    photo.addEventListener('click', () => goal('bn_guide_to_photo'));
    if (!navigator.clipboard?.writeText) return;

    for (const sample of document.querySelectorAll('blockquote[data-template]')) {
        const copy = document.createElement('button');
        copy.type = 'button';
        copy.className = 'template-copy';
        copy.setAttribute('aria-live', 'polite');
        const label = 'Скопировать шаблон';
        copy.textContent = label;
        let reset;
        copy.addEventListener('click', async () => {
            try {
                await navigator.clipboard.writeText(sample.textContent.trim());
                copy.textContent = 'Скопировано';
                goal('bn_guide_copy_template');
            } catch {
                copy.textContent = 'Выделите и скопируйте текст выше';
            }
            clearTimeout(reset);
            reset = setTimeout(() => { copy.textContent = label; }, 3000);
        });
        sample.after(copy);
    }
})();
