const app = document.querySelector("#app");
const status = document.querySelector("#status");
const selectedSeats = new Set();

async function api(path, options = {}) {
  const response = await fetch(path, options);
  const contentType = response.headers.get("content-type") || "";
  const body = contentType.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) throw new Error(typeof body === "string" ? body : body.detail || "request failed");
  return body;
}

function renderLogin() {
  app.innerHTML = `
    <h1>Fixture login</h1>
    <label for="phone">Phone number</label>
    <input id="phone" value="+91 99999 99999" />
    <button id="send-otp">Send OTP</button>
    <label for="otp">OTP</label>
    <input id="otp" value="123456" />
    <button id="verify-otp">Verify OTP</button>
    <p><a href="/booking">Booking fixture</a> · <a href="/form">Form fixture</a></p>
  `;
  document.querySelector("#send-otp").onclick = async () => {
    await api("/api/otp/send", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ phone: document.querySelector("#phone").value }) });
    status.textContent = "OTP sent. Enter it manually or use the fixture value.";
  };
  document.querySelector("#verify-otp").onclick = async () => {
    await api("/api/otp/verify", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ otp: document.querySelector("#otp").value }) });
    location.href = "/booking";
  };
}

function renderBooking() {
  app.innerHTML = `
    <h1>Book movie tickets</h1>
    <label for="city">City</label>
    <input id="city" value="Hyderabad" />
    <label for="movie">Movie</label>
    <select id="movie"><option>Example Movie</option><option>Second Movie</option></select>
    <label for="showtime">Showtime</label>
    <select id="showtime"><option>18:00</option><option>21:00</option></select>
    <h2>Seats</h2>
    <div>${["A1", "A2", "A3", "B1", "B2"].map((seat) => `<button class="seat" data-seat="${seat}">${seat}</button>`).join("")}</div>
    <button id="hold">Propose and hold seats</button>
  `;
  document.querySelectorAll(".seat").forEach((button) => {
    button.onclick = () => {
      if (selectedSeats.has(button.dataset.seat)) selectedSeats.delete(button.dataset.seat);
      else selectedSeats.add(button.dataset.seat);
      button.setAttribute("aria-pressed", selectedSeats.has(button.dataset.seat) ? "true" : "false");
    };
  });
  document.querySelector("#hold").onclick = async () => {
    if (!selectedSeats.size) throw new Error("select at least one seat");
    const result = await api("/api/hold", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ movie: document.querySelector("#movie").value, showtime: document.querySelector("#showtime").value, seats: [...selectedSeats] }) });
    sessionStorage.setItem("hold_id", result.hold_id);
    location.href = "/booking/checkout";
  };
}

function renderCheckout() {
  const holdId = sessionStorage.getItem("hold_id") || new URLSearchParams(location.search).get("hold") || "";
  app.innerHTML = `
    <h1>Checkout</h1>
    <p>Hold: ${holdId}</p>
    <p>Payment is completed by the human in the live browser.</p>
    <button id="pay">Complete fixture payment</button>
  `;
  document.querySelector("#pay").onclick = async () => {
    const result = await api("/api/pay", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ hold_id: holdId }) });
    location.href = `/booking/confirmation?booking_id=${result.booking_id}`;
  };
}

function renderBookingConfirmation() {
  const bookingId = new URLSearchParams(location.search).get("booking_id") || "";
  app.innerHTML = `<h1>Booking confirmed</h1><p id="booking-id">${bookingId}</p><a href="/api/ticket/${bookingId}">Download ticket</a>`;
}

function renderForm() {
  app.innerHTML = `
    <h1>Form upload fixture</h1>
    <label for="name">Name</label><input id="name" value="Ada" />
    <label for="email">Email</label><input id="email" value="ada@example.com" />
    <label for="resume">Resume</label><input id="resume" type="file" />
    <button id="submit-form">Submit form</button>
  `;
  document.querySelector("#submit-form").onclick = async () => {
    const data = new FormData();
    data.append("name", document.querySelector("#name").value);
    data.append("email", document.querySelector("#email").value);
    data.append("file", document.querySelector("#resume").files[0]);
    const result = await api("/api/form/submit", { method: "POST", body: data });
    location.href = `/form/confirmation?reference=${result.reference}`;
  };
}

function renderFormConfirmation() {
  const reference = new URLSearchParams(location.search).get("reference") || "";
  app.innerHTML = `<h1>Form submitted</h1><p id="reference">${reference}</p><a href="/api/receipt/${reference}">Download receipt</a>`;
}

const path = location.pathname;
if (path === "/" || path === "/login") renderLogin();
else if (path === "/booking") renderBooking();
else if (path === "/booking/checkout") renderCheckout();
else if (path === "/booking/confirmation") renderBookingConfirmation();
else if (path === "/form") renderForm();
else if (path === "/form/confirmation") renderFormConfirmation();
else app.textContent = "Fixture page not found";
