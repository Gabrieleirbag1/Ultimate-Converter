// Keep in sync with the *_DOMAINS tuples of src/web.py
const SITE_DOMAINS = {
    Youtube: ['youtube.com', 'youtu.be'],
    TikTok: ['tiktok.com'],
    Reddit: ['reddit.com', 'redd.it'],
    Twitter: ['twitter.com', 'x.com'],
    Instagram: ['instagram.com'],
    Spotify: ['spotify.com', 'spotify.link'],
    SoundCloud: ['soundcloud.com'],
};

function getHostname(url) {
    const trimmed = url.trim();
    try {
        return new URL(trimmed.includes('://') ? trimmed : 'https://' + trimmed).hostname.toLowerCase();
    } catch (e) {
        return '';
    }
}

function checkUrlWebsite(url) {
    const hostname = getHostname(url);
    for (const [site, domains] of Object.entries(SITE_DOMAINS)) {
        if (domains.some(domain => hostname === domain || hostname.endsWith('.' + domain))) {
            return site;
        }
    }
    return null;
}

function checkInstagramUrl(url) {
    const lowerUrl = url.toLowerCase();
    if (lowerUrl.includes('instagram')) {
        if (lowerUrl.match(/\/reels?\//)) {
            return "Reel";
        } else if (lowerUrl.match(/\/p\//)) {
            return "Photo";
        } else if (lowerUrl.match(/\/tv\//)) {
            return "Video";
        } else {
            return "Unknown";
        }
    }
    return null;
}

function handleFileUpload() {
    const file_type = document.getElementById('file-type');
    const file_preview = document.getElementById('file-preview');
    const download_div = document.getElementById('web-div');
    const h4_filename = document.getElementById('h4-filename');
    const url = document.getElementById("url").value;
    
    media = checkUrlWebsite(url);

    file_type.innerHTML = '';

    if (media == "Youtube" || media == "TikTok" || media == "Reddit"){
        types = ["Video", "Audio", "Image"]
    }

    else if (media == "Instagram"){
        if (checkInstagramUrl(url) == "Photo"){
            types = ["Image", "Video"]
        }
        else if (checkInstagramUrl(url) == "Unknown"){
            fileTypeError("Invalid Instagram URL. Please enter a valid URL.", "url");
            return;
        }
        else {
            types = ["Video", "Audio", "Image"]
        }
    }

    else if (media == "Twitter"){
        types = ["Video", "Audio", "Image"]
    }

    else if (media == "Spotify" || media == "SoundCloud"){
        types = ["Audio"]
    }

    else{
        fileTypeError("Media not supported. Please enter a valid URL.", "url");
        return;
    }

    h4_filename.textContent = "Download from " + media;
    download_div.style.display = 'none';
    file_preview.style.display = 'flex';

    types.forEach(format => {
        const option = document.createElement('option');
        option.value = format;
        option.textContent = format;
        file_type.appendChild(option);
    })
    updateFormats();
}

function updateFormats() {
    const file_type = document.getElementById('file-type').value.toLowerCase();
    const file_format = document.getElementById('file-format');
    const resolution_div = document.getElementById('resolution-div');
    const codec_div = document.getElementById('codec-div');

    file_format.innerHTML = '';

    formats[file_type].forEach(format => {
        const option = document.createElement('option');
        option.value = format;
        option.textContent = format;
        file_format.appendChild(option);
    });

    if (resolution_div && codec_div) {
        if ((media === "Youtube") && file_type === "video") {
            resolution_div.style.display = 'flex';
            codec_div.style.display = 'flex';
        } else {
            resolution_div.style.display = 'none';
            codec_div.style.display = 'none';
        }
    }
}

function handleEnterEvent() {
    const urlInput = document.getElementById("url");

    urlInput.addEventListener("keydown", function(event) {
        if (event.key === "Enter") {
            event.preventDefault();
            handleFileUpload();
        }
    });
}

document.addEventListener("DOMContentLoaded", function() {
    handleEnterEvent();
});