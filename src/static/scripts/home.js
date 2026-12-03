// Home page "converter machine": a playful way to show what the site does.
// Each example goes through the machine; the chips pick one, or they cycle on their own.

const DEMOS = [
    { inIcon: 'video', input: 'holiday.mov', outIcon: 'video', output: 'holiday.mp4',
      caption: 'That video your phone recorded? Now it plays everywhere.' },
    { inIcon: 'video', input: 'concert.mp4', outIcon: 'music', output: 'concert.mp3',
      caption: 'Keep only the sound of a video, ready for your playlist.' },
    { inIcon: 'image', input: 'screenshot.png', outIcon: 'image', output: 'screenshot.webp',
      caption: 'Lighter pictures, same look.' },
    { inIcon: 'image', input: 'logo.png', outIcon: 'vector', output: 'logo.svg',
      caption: 'Turn a picture into a vector you can scale forever.' },
    { inIcon: 'archive', input: 'project.7z', outIcon: 'package', output: 'project.zip',
      caption: 'Repack an archive into the format your friends can open.' },
    { inIcon: 'link', input: 'youtube.com/watch…', outIcon: 'music', output: 'song.mp3',
      caption: 'Paste a YouTube, TikTok, X, Instagram, Spotify or SoundCloud link, get the file.' },
];

const CYCLE_MS = 3500;
const PROCESS_MS = 700;

function initHomeDemo() {
    const machine = document.getElementById('machine');
    if (!machine) {
        return;
    }
    const input = document.getElementById('demo-in');
    const output = document.getElementById('demo-out');
    const caption = document.getElementById('demo-caption');
    const chips = document.querySelectorAll('.chip[data-demo]');
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    let current = 0;
    let timer = null;
    let pending = null;

    function setTile(tile, icon, name) {
        tile.querySelector('use').setAttribute('href', '#i-' + icon);
        tile.querySelector('.tile-name').textContent = name;
    }

    function show(index) {
        const demo = DEMOS[index];
        current = index;
        chips.forEach(chip => chip.classList.toggle('active', Number(chip.dataset.demo) === index));
        setTile(input, demo.inIcon, demo.input);
        caption.textContent = demo.caption;

        clearTimeout(pending);
        if (reduceMotion) {
            setTile(output, demo.outIcon, demo.output);
            return;
        }
        // The file goes in, the gear spins, the converted file pops out
        machine.classList.remove('done');
        machine.classList.add('processing');
        pending = setTimeout(() => {
            setTile(output, demo.outIcon, demo.output);
            machine.classList.remove('processing');
            machine.classList.add('done');
        }, PROCESS_MS);
    }

    function startCycle() {
        clearInterval(timer);
        if (!reduceMotion) {
            timer = setInterval(() => show((current + 1) % DEMOS.length), CYCLE_MS);
        }
    }

    chips.forEach(chip => chip.addEventListener('click', () => {
        show(Number(chip.dataset.demo));
        startCycle();
    }));

    // Pause while the user hovers the playground
    const playground = machine.closest('.playground');
    playground.addEventListener('mouseenter', () => clearInterval(timer));
    playground.addEventListener('mouseleave', startCycle);

    show(0);
    startCycle();
}

document.addEventListener('DOMContentLoaded', initHomeDemo);
