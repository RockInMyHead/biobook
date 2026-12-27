(() => {
    const options = document.querySelectorAll('.lj-chat-options button');
    options.forEach(button => {
        button.addEventListener('click', () => {
            options.forEach(option => {
                const selected = option === button;
                option.setAttribute('aria-pressed', String(selected));
                document.getElementById(option.getAttribute('aria-controls')).hidden = !selected;
            });
        });
    });
})();
