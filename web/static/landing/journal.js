(() => {
    const demo = document.querySelector('.journal-demo');
    let currentStep;

    function closeNote() {
        if (!currentStep) return;
        document.getElementById(currentStep.getAttribute('aria-controls')).hidden = true;
        demo.classList.remove('is-reading');
        currentStep.focus();
        currentStep = null;
    }

    demo.querySelectorAll('.journal-step').forEach(step => {
        const note = document.getElementById(step.getAttribute('aria-controls'));
        const back = note.querySelector('.journal-back');
        step.addEventListener('click', () => {
            currentStep = step;
            demo.classList.add('is-reading');
            note.hidden = false;
            back.focus();
        });
        back.addEventListener('click', closeNote);
    });
    demo.addEventListener('keydown', event => {
        if (event.key === 'Escape') closeNote();
    });

    const next = document.querySelector('.lecture-next');
    const variants = document.querySelectorAll('.lecture-exchange, .lecture-next span:not(.lj-icon)');
    next.addEventListener('click', () => {
        variants.forEach(variant => { variant.hidden = !variant.hidden; });
    });
})();
