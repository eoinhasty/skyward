"use strict";
/* Drifting smoke for the launcher, drawn live in WebGL: domain-warped fractal noise, thickest near the
   ground and thinning upward, sliding slowly to the left like the haze on Skyrim's main menu.
   Rendered at half resolution (the noise is soft, so upscaling costs nothing) and capped at 30 fps. */
(function () {
  const canvas = document.getElementById("smoke");
  const gl = canvas && canvas.getContext("webgl", { premultipliedAlpha: true, alpha: true, antialias: false });
  if (!gl) return;

  const VS = "attribute vec2 p; void main(){ gl_Position = vec4(p, 0.0, 1.0); }";
  const FS = `
precision highp float;
#define GAIN 0.72
uniform vec2 res;
uniform float unit;
uniform float t;
float hash(vec2 p) { p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
float noise(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x), mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
}
float fbm(vec2 p) {
  float v = 0.0, a = 0.5;
  mat2 m = mat2(1.6, 1.2, -1.2, 1.6);
  for (int i = 0; i < 6; i++) { v += a * noise(p); p = m * p; a *= 0.5; }
  return v;
}
void main() {
  vec2 uv = gl_FragCoord.xy / unit;             // sized by the screen, not the window: still while resizing
  float y = gl_FragCoord.y / res.y;              // 0 at the bottom
  float s = t * 0.018;
  vec2 base = uv * vec2(1.25, 2.1);              // stretched sideways: smoke lies in long drifts
  vec2 q = vec2(fbm(base + vec2(s, 0.0)), fbm(base + vec2(5.2, 1.3) - vec2(s * 0.7, 0.0)));
  vec2 r = vec2(fbm(base + 3.2 * q + vec2(1.7 - s * 1.6, 9.2)), fbm(base + 3.2 * q + vec2(8.3, 2.8 + s * 0.4)));
  float f = fbm(base + 2.6 * r + vec2(-s * 2.2, 0.0));
  // measured: f sits mostly between 0.21 and 0.54 (median 0.35); map 0.33..0.58 to clear air -> dense curls
  float wisps = smoothstep(0.27, 0.56, f);
  wisps *= wisps * (3.0 - 2.0 * wisps);          // a second smoothstep sharpens the curl edges
  float ground = 1.0 - smoothstep(0.0, 1.0, y);  // thick near the ground, thin up high (edges must ascend in GLSL)
  float a = wisps * (0.05 + 0.85 * pow(ground, 1.6)) * GAIN;
  vec3 col = mix(vec3(0.55, 0.57, 0.61), vec3(0.95, 0.95, 0.97), smoothstep(0.38, 0.62, f));
  gl_FragColor = vec4(col * a, a);
}`;
  function shader(type, src) {
    const s = gl.createShader(type);
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
      console.warn(gl.getShaderInfoLog(s));
      return null;
    }
    return s;
  }
  const vs = shader(gl.VERTEX_SHADER, VS),
    fs = shader(gl.FRAGMENT_SHADER, FS);
  if (!vs || !fs) return;
  const prog = gl.createProgram();
  gl.attachShader(prog, vs);
  gl.attachShader(prog, fs);
  gl.linkProgram(prog);
  gl.useProgram(prog);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(prog, "p");
  gl.enableVertexAttribArray(loc);
  gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const uRes = gl.getUniformLocation(prog, "res"),
    uUnit = gl.getUniformLocation(prog, "unit"),
    uT = gl.getUniformLocation(prog, "t");

  const SCALE = 0.5;
  const t0 = performance.now() - 40000; // start mid-drift, not from a uniform field
  let last = 0;
  function draw(now) {
    gl.uniform2f(uRes, canvas.width, canvas.height);
    // the curls' size: the screen's height (a maximised window looks as it always did), never the window's,
    // which zoomed the whole field in and out while an edge was dragged
    gl.uniform1f(uUnit, Math.max(1, (screen.availHeight || innerHeight) * SCALE));
    gl.uniform1f(uT, (now - t0) / 1000);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }
  function resize() {
    canvas.width = Math.max(1, Math.round(innerWidth * SCALE));
    canvas.height = Math.max(1, Math.round(innerHeight * SCALE));
    gl.viewport(0, 0, canvas.width, canvas.height);
    draw(performance.now()); // a resized canvas is blank until drawn: at once, not at the next frame
  }
  resize();
  addEventListener("resize", resize);

  function frame(now) {
    requestAnimationFrame(frame);
    if (now - last < 33 || document.hidden || getComputedStyle(canvas).opacity === "0") return;
    last = now;
    draw(now);
  }
  requestAnimationFrame(frame);
})();
