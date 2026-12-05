(function () {
  const map = L.map("map").setView([39.8283, -98.5795], 4);

  L.tileLayer("https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png", {
    maxZoom: 19,
    attribution: "&copy; OpenStreetMap contributors &copy; CARTO",
  }).addTo(map);

  const routeLayer = L.layerGroup().addTo(map);

  const form = document.getElementById("route-form");
  const startInput = document.getElementById("start-input");
  const finishInput = document.getElementById("finish-input");
  const submitBtn = document.getElementById("submit-btn");
  const statusBanner = document.getElementById("status-banner");
  const summarySection = document.getElementById("summary-section");
  const stopsSection = document.getElementById("stops-section");
  const stopsList = document.getElementById("stops-list");

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function showError(message) {
    statusBanner.textContent = message;
    statusBanner.classList.remove("hidden");
  }

  function clearError() {
    statusBanner.textContent = "";
    statusBanner.classList.add("hidden");
  }

  function makeStopIcon(num) {
    return L.divIcon({
      className: "",
      html: `<div class="fuel-pin">${num}</div>`,
      iconSize: [24, 24],
      iconAnchor: [12, 12],
      popupAnchor: [0, -12],
    });
  }

  function renderRoute(data) {
    routeLayer.clearLayers();
    stopsList.innerHTML = "";

    const polyline = L.geoJSON(data.route.geometry, {
      style: { color: "#1d4ed8", weight: 4, opacity: 0.88 },
    }).addTo(routeLayer);

    L.circleMarker([data.start.latitude, data.start.longitude], {
      radius: 8,
      fillColor: "#15803d",
      color: "#ffffff",
      weight: 2.5,
      fillOpacity: 1,
    })
      .bindPopup(`<strong>Start</strong><br>${escapeHtml(data.start.label)}`)
      .addTo(routeLayer);

    L.circleMarker([data.finish.latitude, data.finish.longitude], {
      radius: 8,
      fillColor: "#b91c1c",
      color: "#ffffff",
      weight: 2.5,
      fillOpacity: 1,
    })
      .bindPopup(`<strong>Finish</strong><br>${escapeHtml(data.finish.label)}`)
      .addTo(routeLayer);

    data.fuel_stops.forEach((stop, idx) => {
      const stopNum = idx + 1;
      const popupHtml =
        `<strong>#${stopNum} ${escapeHtml(stop.name)}</strong><br>` +
        `${escapeHtml(stop.address)}<br>` +
        `${escapeHtml(stop.city)}, ${escapeHtml(stop.state)} (Mile ${stop.mile_marker.toFixed(1)})<br>` +
        `Price: <strong>$${stop.retail_price.toFixed(3)}/gal</strong><br>` +
        `Fill: ${stop.gallons_to_fill.toFixed(2)} gal &middot; <strong>$${stop.cost_usd.toFixed(2)}</strong>`;

      const marker = L.marker([stop.latitude, stop.longitude], {
        icon: makeStopIcon(stopNum),
      })
        .bindPopup(popupHtml)
        .addTo(routeLayer);

      const li = document.createElement("li");
      li.className = "stop-card";
      li.innerHTML = `
        <div class="stop-top">
          <span class="stop-name">${stopNum}. ${escapeHtml(stop.name)}</span>
          <span class="stop-price mono">$${stop.retail_price.toFixed(3)}/gal</span>
        </div>
        <div class="stop-meta">${escapeHtml(stop.city)}, ${escapeHtml(stop.state)} &middot; Mile ${stop.mile_marker.toFixed(1)}</div>
        <div class="stop-fill mono">${stop.gallons_to_fill.toFixed(2)} gal &middot; $${stop.cost_usd.toFixed(2)}</div>
      `;

      li.addEventListener("click", () => {
        stopsList.querySelectorAll(".stop-card.active").forEach((el) => el.classList.remove("active"));
        li.classList.add("active");
        map.setView([stop.latitude, stop.longitude], Math.max(map.getZoom(), 8));
        marker.openPopup();
      });

      stopsList.appendChild(li);
    });

    document.getElementById("stat-distance").textContent = `${data.route.distance_miles.toLocaleString()} mi`;
    document.getElementById("stat-cost").textContent = `$${data.fuel_summary.total_fuel_cost_usd.toFixed(2)}`;
    document.getElementById("stat-gallons").textContent = `${data.fuel_summary.total_gallons.toFixed(1)} gal`;
    document.getElementById("stat-avg-price").textContent = `$${data.fuel_summary.average_price_per_gallon.toFixed(3)}`;
    document.getElementById("stops-count").textContent = String(data.fuel_summary.stops_count);

    summarySection.classList.remove("hidden");
    stopsSection.classList.remove("hidden");

    const bounds = polyline.getBounds();
    if (bounds.isValid()) {
      map.fitBounds(bounds, { padding: [40, 40] });
    }
  }

  async function fetchAndRender(start, finish) {
    clearError();
    submitBtn.disabled = true;
    submitBtn.textContent = "Calculating...";

    try {
      const resp = await fetch("/api/route/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ start, finish }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        const msg = data.error || data.non_field_errors?.[0] || "Failed to calculate route.";
        showError(msg);
        return;
      }
      renderRoute(data);
    } catch (err) {
      showError("Network error while contacting routing API.");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Plan Route";
    }
  }

  function runRoute(start, finish) {
    const url = new URL(window.location.href);
    url.pathname = "/map/";
    url.searchParams.set("start", start);
    url.searchParams.set("finish", finish);
    window.history.replaceState({}, "", url);
    fetchAndRender(start, finish);
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const start = startInput.value.trim();
    const finish = finishInput.value.trim();
    if (!start || !finish) return;
    runRoute(start, finish);
  });

  document.querySelectorAll(".preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const start = btn.dataset.start;
      const finish = btn.dataset.finish;
      startInput.value = start;
      finishInput.value = finish;
      runRoute(start, finish);
    });
  });

  if (startInput.value.trim() && finishInput.value.trim()) {
    fetchAndRender(startInput.value.trim(), finishInput.value.trim());
  }
})();
