'use strict';

const plot = document.getElementById('plot');
const years = document.getElementById('years');
const errorMessage = document.getElementById('calendar-error');
const output = 'https://raw.githubusercontent.com/malirty/malirty/refs/heads/output';
const crop = '#svgView(viewBox(18%2C37%2C732%2C134);preserveAspectRatio(xMinYMin%20meet))';
let displayedYear = '2026';
let pending;

years.addEventListener('change', async (event) => {
  const year = event.target.value;
  if (!event.target.matches('input[name="year"]')) return;

  pending?.remove();
  pending = undefined;
  errorMessage.hidden = true;
  if (year === displayedYear) {
    plot.removeAttribute('aria-busy');
    return;
  }

  const picture = plot.querySelector('picture').cloneNode(true);
  const image = picture.querySelector('img');
  picture.querySelector('source').srcset = `${output}/activity-${year}-light.svg${crop}`;
  image.src = `${output}/activity-${year}-dark.svg${crop}`;
  image.alt = `Animated GitHub contributions for ${year}`;
  picture.hidden = true;
  pending = picture;
  plot.setAttribute('aria-busy', 'true');
  plot.append(picture);

  try {
    await image.decode();
    if (pending !== picture) return;
    plot.querySelector('picture').remove();
    picture.hidden = false;
    displayedYear = year;
  } catch {
    if (pending !== picture) return;
    picture.remove();
    document.getElementById(`year-${displayedYear}`).checked = true;
    errorMessage.textContent = `Could not load ${year}. Select the year again to retry.`;
    errorMessage.hidden = false;
  } finally {
    if (pending === picture) {
      pending = undefined;
      plot.removeAttribute('aria-busy');
    }
  }
});
