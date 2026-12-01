function showCopied() {
    const shareIcon = document.getElementById('share-icon');
    const checkIcon = document.getElementById('check-icon');

    shareIcon.style.display = 'none';
    checkIcon.style.display = 'block';

    setTimeout(function() {
        checkIcon.style.display = 'none';
        shareIcon.style.display = 'block';
    }, 1500);
}

function copyToClipboard() {
    const copyText = document.getElementById('share-link');

    if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(copyText.value).then(showCopied);
        return;
    }
    // Fallback for plain http
    copyText.select();
    document.execCommand('copy');
    showCopied();
}
