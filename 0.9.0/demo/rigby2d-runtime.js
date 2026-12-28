var Rigby = (function(exports) {
	Object.defineProperty(exports, Symbol.toStringTag, { value: "Module" });
	//#region \0rolldown/runtime.js
	var __defProp = Object.defineProperty;
	var __exportAll = (all, no_symbols) => {
		let target = {};
		for (var name in all) __defProp(target, name, {
			get: all[name],
			enumerable: true
		});
		if (!no_symbols) __defProp(target, Symbol.toStringTag, { value: "Module" });
		return target;
	};
	//#endregion
	//#region src/core/curve.js
	var curve_exports = /* @__PURE__ */ __exportAll({
		EASE_IN: () => EASE_IN,
		EASE_IN_OUT: () => EASE_IN_OUT,
		EASE_OUT: () => EASE_OUT,
		LINEAR: () => LINEAR,
		STEPPED: () => STEPPED,
		bezierFor: () => bezierFor,
		cloneCurve: () => cloneCurve,
		curveEquals: () => curveEquals,
		ease: () => ease,
		isBezier: () => isBezier
	});
	const LINEAR = "linear";
	const STEPPED = "stepped";
	const EASE_IN_OUT = Object.freeze({ bezier: Object.freeze([
		.42,
		0,
		.58,
		1
	]) });
	const EASE_IN = Object.freeze({ bezier: Object.freeze([
		.42,
		0,
		1,
		1
	]) });
	const EASE_OUT = Object.freeze({ bezier: Object.freeze([
		0,
		0,
		.58,
		1
	]) });
	const isObject = (c) => c !== null && typeof c === "object";
	const isQuad = (b) => Array.isArray(b) && b.length === 4;
	function isBezier(c) {
		return isObject(c) && (isQuad(c.bezier) || Array.isArray(c.beziers) && c.beziers.length > 0);
	}
	/** Returns an independent, normalized copy of a curve (unknown values become linear). */
	function cloneCurve(c) {
		if (c === "stepped") return STEPPED;
		let out = LINEAR;
		if (isObject(c) && isQuad(c.bezier)) out = { bezier: c.bezier.map(Number) };
		else if (isObject(c) && Array.isArray(c.beziers) && c.beziers.length && c.beziers.every(isQuad)) out = { beziers: c.beziers.map((b) => b.map(Number)) };
		if (out !== "linear" && isObject(c.src)) out.src = JSON.parse(JSON.stringify(c.src));
		return out;
	}
	function curveEquals(a, b) {
		if (isObject(a) && isObject(b)) return JSON.stringify(a) === JSON.stringify(b);
		return a === b;
	}
	/** The normalized bezier used for value `component`, or null for linear/stepped. */
	function bezierFor(curve, component = 0) {
		if (!isObject(curve)) return null;
		if (isQuad(curve.bezier)) return curve.bezier;
		if (Array.isArray(curve.beziers)) return curve.beziers[component] ?? curve.beziers[0] ?? null;
		return null;
	}
	const clamp01 = (t) => Math.min(1, Math.max(0, t));
	/** Maps linear progress `t` in [0, 1] to eased progress for value `component` of a key. */
	function ease(curve, t, component = 0) {
		t = clamp01(t);
		if (curve === "stepped") return 0;
		const b = bezierFor(curve, component);
		return b ? bezierYForX(b[0], b[1], b[2], b[3], t) : t;
	}
	function cubic$1(p1, p2, t) {
		const u = 1 - t;
		return 3 * u * u * t * p1 + 3 * u * t * t * p2 + t * t * t;
	}
	function cubicDerivative(p1, p2, t) {
		const u = 1 - t;
		return 3 * u * u * p1 + 6 * u * t * (p2 - p1) + 3 * t * t * (1 - p2);
	}
	function bezierYForX(x1, y1, x2, y2, x) {
		x1 = clamp01(x1);
		x2 = clamp01(x2);
		let t = x;
		for (let i = 0; i < 8; i++) {
			const err = cubic$1(x1, x2, t) - x;
			if (Math.abs(err) < 1e-5) return cubic$1(y1, y2, t);
			const d = cubicDerivative(x1, x2, t);
			if (Math.abs(d) < 1e-6) break;
			t = clamp01(t - err / d);
		}
		let lo = 0;
		let hi = 1;
		t = x;
		for (let i = 0; i < 30; i++) {
			const v = cubic$1(x1, x2, t);
			if (Math.abs(v - x) < 1e-5) break;
			if (v < x) lo = t;
			else hi = t;
			t = (lo + hi) * .5;
		}
		return cubic$1(y1, y2, t);
	}
	//#endregion
	//#region src/core/math.js
	const DEG$2 = Math.PI / 180;
	function lerp(a, b, t) {
		return a + (b - a) * t;
	}
	/** A transform with translation and rotation (scale 1, no shear). */
	function transform(x = 0, y = 0, rotation = 0) {
		return {
			x,
			y,
			rotation,
			scale_x: 1,
			scale_y: 1,
			shear_x: 0,
			shear_y: 0
		};
	}
	function identityTransform() {
		return transform();
	}
	/** Copies transform `src` into `dst` and returns `dst`. */
	function copyTransform(src, dst) {
		dst.x = src.x;
		dst.y = src.y;
		dst.rotation = src.rotation;
		dst.scale_x = src.scale_x;
		dst.scale_y = src.scale_y;
		dst.shear_x = src.shear_x ?? 0;
		dst.shear_y = src.shear_y ?? 0;
		return dst;
	}
	function cloneTransform(t) {
		return {
			x: t.x,
			y: t.y,
			rotation: t.rotation,
			scale_x: t.scale_x,
			scale_y: t.scale_y,
			shear_x: t.shear_x ?? 0,
			shear_y: t.shear_y ?? 0
		};
	}
	/**
	* The X axis points along rotation + shear_x; the Y axis along rotation + 90 + shear_y. Writes
	* into `out` when given.
	*/
	function toAffine(t, out = new Affine()) {
		const rx = (t.rotation + (t.shear_x ?? 0)) * DEG$2;
		const ry = (t.rotation + 90 + (t.shear_y ?? 0)) * DEG$2;
		return out.set(Math.cos(rx) * t.scale_x, Math.sin(rx) * t.scale_x, Math.cos(ry) * t.scale_y, Math.sin(ry) * t.scale_y, t.x, t.y);
	}
	/** Linear interpolation between two transforms (rotation is not wrapped). */
	function lerpTransform(a, b, t) {
		return {
			x: lerp(a.x, b.x, t),
			y: lerp(a.y, b.y, t),
			rotation: lerp(a.rotation, b.rotation, t),
			scale_x: lerp(a.scale_x, b.scale_x, t),
			scale_y: lerp(a.scale_y, b.scale_y, t),
			shear_x: lerp(a.shear_x ?? 0, b.shear_x ?? 0, t),
			shear_y: lerp(a.shear_y ?? 0, b.shear_y ?? 0, t)
		};
	}
	/** Wraps an angle in degrees to (-180, 180]. */
	function wrapDegrees(d) {
		d = ((d + 180) % 360 + 360) % 360 - 180;
		return d === -180 ? 180 : d;
	}
	/** 2D affine matrix mapping (x, y) to (a*x + c*y + tx, b*x + d*y + ty). */
	var Affine = class Affine {
		constructor(a = 1, b = 0, c = 0, d = 1, tx = 0, ty = 0) {
			this.a = a;
			this.b = b;
			this.c = c;
			this.d = d;
			this.tx = tx;
			this.ty = ty;
		}
		static identity() {
			return new Affine();
		}
		clone() {
			return new Affine(this.a, this.b, this.c, this.d, this.tx, this.ty);
		}
		set(a, b, c, d, tx, ty) {
			this.a = a;
			this.b = b;
			this.c = c;
			this.d = d;
			this.tx = tx;
			this.ty = ty;
			return this;
		}
		/** Writes `l * r` into `out` (which may be `l` or `r`) and returns it. */
		static multiply(l, r, out) {
			return out.set(l.a * r.a + l.c * r.b, l.b * r.a + l.d * r.b, l.a * r.c + l.c * r.d, l.b * r.c + l.d * r.d, l.a * r.tx + l.c * r.ty + l.tx, l.b * r.tx + l.d * r.ty + l.ty);
		}
		/** `this * rhs`: applies `rhs` first, then `this`. */
		mul(r) {
			return new Affine(this.a * r.a + this.c * r.b, this.b * r.a + this.d * r.b, this.a * r.c + this.c * r.d, this.b * r.c + this.d * r.d, this.a * r.tx + this.c * r.ty + this.tx, this.b * r.tx + this.d * r.ty + this.ty);
		}
		determinant() {
			return this.a * this.d - this.b * this.c;
		}
		inverse() {
			const det = this.determinant();
			if (Math.abs(det) < 1e-12) return new Affine();
			const inv = 1 / det;
			const a = this.d * inv;
			const b = -this.b * inv;
			const c = -this.c * inv;
			const d = this.a * inv;
			return new Affine(a, b, c, d, -(a * this.tx + c * this.ty), -(b * this.tx + d * this.ty));
		}
		apply(p) {
			return [this.a * p[0] + this.c * p[1] + this.tx, this.b * p[0] + this.d * p[1] + this.ty];
		}
		/** Applies only the linear part (no translation), for direction vectors. */
		applyVector(v) {
			return [this.a * v[0] + this.c * v[1], this.b * v[0] + this.d * v[1]];
		}
		/** World rotation of the X axis, in degrees. */
		rotation() {
			return Math.atan2(this.b, this.a) / DEG$2;
		}
		/**
		* Decomposes into translation, rotation, scale and Y shear (shear_x is always 0). Reflection is
		* expressed as a negative Y scale.
		*/
		decompose() {
			const scale_x = Math.hypot(this.a, this.b);
			if (scale_x < 1e-12) return {
				x: this.tx,
				y: this.ty,
				rotation: 0,
				scale_x: 0,
				scale_y: 0,
				shear_x: 0,
				shear_y: 0
			};
			const rotation = this.rotation();
			const det = this.determinant();
			const scale_y = Math.hypot(this.c, this.d) * (det < 0 ? -1 : 1);
			const shear_y = wrapDegrees((scale_y === 0 ? rotation + 90 : Math.atan2(this.d / scale_y, this.c / scale_y) / DEG$2) - rotation - 90);
			return {
				x: this.tx,
				y: this.ty,
				rotation,
				scale_x,
				scale_y,
				shear_x: 0,
				shear_y: Math.abs(shear_y) < 1e-9 ? 0 : shear_y
			};
		}
	};
	//#endregion
	//#region src/core/animation.js
	/** Bone channels edited with the transform tools. Each is also the timeline property holding its keys. */
	const CHANNELS = [
		"rotate",
		"translate",
		"scale",
		"shear"
	];
	/** Single-axis bone channels (keyed separately from their combined channel). */
	const SPLIT_CHANNELS = [
		"translateX",
		"translateY",
		"scaleX",
		"scaleY",
		"shearX",
		"shearY"
	];
	/** Every bone timeline channel, in application order. `inherit` keys hold an inherit mode name. */
	const BONE_CHANNELS = [
		...CHANNELS,
		...SPLIT_CHANNELS,
		"inherit"
	];
	/** Slot timeline channels: attachment name, rgba, rgb, alpha, rgba2 (light rgba + dark rgb), rgb2. */
	const SLOT_CHANNELS = [
		"attachment",
		"color",
		"rgb",
		"alpha",
		"rgba2",
		"rgb2"
	];
	function makeKey(time, value, curve = LINEAR) {
		return {
			time,
			value,
			curve
		};
	}
	function copyValue(v) {
		return Array.isArray(v) ? v.slice() : v;
	}
	function interpolate(a, b, t, curve) {
		if (typeof a === "number") return lerp(a, b, ease(curve, t, 0));
		if (Array.isArray(a)) return a.map((v, i) => lerp(v, b[i], ease(curve, t, i)));
		return a;
	}
	/** Samples a sorted key list at `time`. Returns `undefined` for an empty list. */
	function sample(keys, time) {
		if (!keys || keys.length === 0) return void 0;
		if (time <= keys[0].time) return copyValue(keys[0].value);
		const next = partitionPoint(keys, (k) => k.time <= time);
		if (next >= keys.length) return copyValue(keys[keys.length - 1].value);
		const a = keys[next - 1];
		const b = keys[next];
		const span = b.time - a.time;
		const t = span > 0 ? (time - a.time) / span : 1;
		return interpolate(a.value, b.value, t, a.curve);
	}
	const componentOf = (k, c) => Array.isArray(k.value) ? k.value[c] : k.value;
	/** Samples component `c` of numeric keys at `time` (keys must not be empty). */
	function sampleComponent(keys, time, c = 0) {
		if (time <= keys[0].time) return componentOf(keys[0], c);
		const next = partitionPoint(keys, (k) => k.time <= time);
		if (next >= keys.length) return componentOf(keys[keys.length - 1], c);
		const a = keys[next - 1];
		const b = keys[next];
		const span = b.time - a.time;
		const va = componentOf(a, c);
		return va + (componentOf(b, c) - va) * ease(a.curve, span > 0 ? (time - a.time) / span : 1, c);
	}
	/** Index of the last key at or before `time`, or -1. */
	function keyIndexAt(keys, time) {
		return partitionPoint(keys, (k) => k.time <= time) - 1;
	}
	function partitionPoint(keys, pred) {
		let lo = 0;
		let hi = keys.length;
		while (lo < hi) {
			const mid = lo + hi >> 1;
			if (pred(keys[mid])) lo = mid + 1;
			else hi = mid;
		}
		return lo;
	}
	/**
	* Inserts or replaces the key at `time` (within half a millisecond), keeping keys sorted.
	* Returns the index of the key.
	*/
	function setKey(keys, time, value, curve = LINEAR) {
		const i = keys.findIndex((k) => Math.abs(k.time - time) < 5e-4);
		if (i >= 0) {
			keys[i].value = value;
			return i;
		}
		const at = partitionPoint(keys, (k) => k.time < time);
		keys.splice(at, 0, makeKey(time, value, curve));
		return at;
	}
	/** Re-sorts keys after a time change, returning the new index of the key formerly at `index`. */
	function resort(keys, index) {
		let i = index;
		const swap = (x, y) => [keys[x], keys[y]] = [keys[y], keys[x]];
		while (i > 0 && keys[i - 1].time > keys[i].time) {
			swap(i - 1, i);
			i--;
		}
		while (i + 1 < keys.length && keys[i + 1].time < keys[i].time) {
			swap(i + 1, i);
			i++;
		}
		return i;
	}
	function emptyBoneTimeline(bone) {
		const tl = { bone };
		for (const ch of BONE_CHANNELS) tl[ch] = [];
		return tl;
	}
	function emptySlotTimeline(slot) {
		const tl = { slot };
		for (const ch of SLOT_CHANNELS) tl[ch] = [];
		return tl;
	}
	var Animation = class {
		constructor(name = "", duration = 0) {
			this.name = name;
			this.duration = duration;
			/** Bone timelines: { bone, rotate, translate, scale, shear, translateX, ..., inherit }. */
			this.bones = [];
			/** Slot timelines: { slot, attachment, color, rgb, alpha, rgba2, rgb2 }. */
			this.slots = [];
			/**
			* Mesh deformation: { skin (name or null for the default skin), slot, attachment, keys }.
			* Key values are { offset, vertices }: deltas added to the setup vertices from `offset` on.
			*/
			this.deform = [];
			/** Draw order keys; values are [{ slot, offset }] relative to setup order, or null for setup order. */
			this.drawOrder = [];
			/** Event keys: { time, name, int?, float?, string?, volume?, balance? }. */
			this.events = [];
			/** IK constraint timelines: { constraint, keys } with values { mix, softness, bendPositive, compress, stretch }. */
			this.ik = [];
			/** Timelines Rigby2D keeps but does not evaluate yet (transform/path/physics constraints, sequences). */
			this.extra = {};
		}
		boneTimeline(bone) {
			return this.bones.find((t) => t.bone === bone);
		}
		boneTimelineMut(bone) {
			let tl = this.boneTimeline(bone);
			if (!tl) {
				tl = emptyBoneTimeline(bone);
				this.bones.push(tl);
			}
			return tl;
		}
		slotTimeline(slot) {
			return this.slots.find((t) => t.slot === slot);
		}
		slotTimelineMut(slot) {
			let tl = this.slotTimeline(slot);
			if (!tl) {
				tl = emptySlotTimeline(slot);
				this.slots.push(tl);
			}
			return tl;
		}
		/** Drops empty timelines. */
		prune() {
			this.bones = this.bones.filter((t) => BONE_CHANNELS.some((ch) => t[ch].length));
			this.slots = this.slots.filter((t) => SLOT_CHANNELS.some((ch) => t[ch].length));
			this.deform = this.deform.filter((t) => t.keys.length);
			this.ik = this.ik.filter((t) => t.keys.length);
		}
		/** Time of the last key, useful to suggest a duration. */
		lastKeyTime() {
			let max = 0;
			const scan = (keys) => {
				for (const k of keys) max = Math.max(max, k.time);
			};
			for (const t of this.bones) for (const ch of BONE_CHANNELS) scan(t[ch]);
			for (const t of this.slots) for (const ch of SLOT_CHANNELS) scan(t[ch]);
			for (const t of this.deform) scan(t.keys);
			for (const t of this.ik) scan(t.keys);
			scan(this.drawOrder);
			scan(this.events);
			return max;
		}
	};
	//#endregion
	//#region src/core/constraintdata.js
	const LEGACY_TYPES = [
		"transform",
		"path",
		"physics"
	];
	/**
	* Every constraint in application order: { type, name, order, ik } for IK (index into sk.ik) or
	* { type, name, order, data, entry } for the others (`data` is the editable JSON object).
	*/
	function listConstraints(sk) {
		const out = sk.ik.map((c, ik) => ({
			type: "ik",
			name: c.name,
			order: c.order ?? ik,
			ik
		}));
		for (const entry of sk.extra?.constraints ?? []) out.push({
			type: entry.data.type,
			name: entry.data.name,
			order: entry.index,
			data: entry.data,
			entry
		});
		for (const type of LEGACY_TYPES) (sk.extra?.[type] ?? []).forEach((data, i) => out.push({
			type,
			name: data.name,
			order: data.order ?? i,
			data,
			legacy: type
		}));
		return out.sort((a, b) => a.order - b.order);
	}
	function setOrder(sk, c, order) {
		if (c.type === "ik") sk.ik[c.ik].order = order;
		else if (c.entry) c.entry.index = order;
		else c.data.order = order;
	}
	/** Renumbers the application order 0..n-1, keeping the current order. */
	function normalizeOrder(sk) {
		listConstraints(sk).forEach((c, i) => setOrder(sk, c, i));
	}
	/** Deletes a constraint by name, with its animation keys and skin memberships. */
	function removeConstraint(sk, name) {
		const c = listConstraints(sk).find((x) => x.name === name);
		if (!c) return false;
		if (c.type === "ik") {
			sk.ik.splice(c.ik, 1);
			for (const a of sk.animations) {
				a.ik = a.ik.filter((t) => t.constraint !== c.ik);
				for (const t of a.ik) if (t.constraint > c.ik) t.constraint--;
			}
			for (const skin of sk.skins) skin.ik = skin.ik.filter((i) => i !== c.ik).map((i) => i > c.ik ? i - 1 : i);
		} else {
			if (c.entry) sk.extra.constraints.splice(sk.extra.constraints.indexOf(c.entry), 1);
			else sk.extra[c.legacy].splice(sk.extra[c.legacy].indexOf(c.data), 1);
			for (const a of sk.animations) if (a.extra?.[c.type]) delete a.extra[c.type][name];
			for (const skin of sk.skins) for (const key of ["constraints", ...LEGACY_TYPES]) removeName(skin.extra?.[key], name);
		}
		normalizeOrder(sk);
		return true;
	}
	function removeName(list, name) {
		if (!Array.isArray(list)) return;
		const i = list.indexOf(name);
		if (i >= 0) list.splice(i, 1);
	}
	/**
	* Non-IK constraints, flagged `path` when `target`/`slot` name a slot (path constraints);
	* otherwise an older `target` names the source bone.
	*/
	function rawConstraints(sk) {
		return listConstraints(sk).filter((c) => c.type !== "ik").map((c) => ({
			...c,
			path: c.type === "path"
		}));
	}
	/** Removes constraints that refer to bones or slots that no longer exist. Returns their names. */
	function pruneConstraints(sk) {
		const bones = new Set(sk.bones.map((b) => b.name));
		const slots = new Set(sk.slots.map((s) => s.name));
		const removed = [];
		for (const c of rawConstraints(sk)) {
			const d = c.data;
			const boneNames = [...d.bones ?? [], ...["bone", "source"].map((k) => d[k]).filter((v) => v !== void 0)];
			if (!c.path && d.target !== void 0) boneNames.push(d.target);
			const slotNames = c.path ? [d.slot ?? d.target].filter((v) => v !== void 0) : [];
			const missingBone = boneNames.some((n) => !bones.has(n));
			const emptyBones = Array.isArray(d.bones) && d.bones.length === 0 && c.type !== "slider" && c.type !== "physics";
			if (missingBone || emptyBones || slotNames.some((n) => !slots.has(n))) removed.push(c.name);
		}
		for (const name of removed) removeConstraint(sk, name);
		return removed;
	}
	//#endregion
	//#region src/core/poses.js
	const FIELDS = [
		"x",
		"y",
		"rotation",
		"scale_x",
		"scale_y",
		"shear_x",
		"shear_y"
	];
	/** Validated poses from stored data. */
	function readPoses(list) {
		if (!Array.isArray(list)) return [];
		return list.filter((p) => p && typeof p.name === "string").map((p) => ({
			name: p.name,
			bones: Object.fromEntries(Object.entries(p.bones ?? {}).filter(([, t]) => t && typeof t === "object").map(([n, t]) => [n, Object.fromEntries(FIELDS.map((f) => [f, typeof t[f] === "number" && Number.isFinite(t[f]) ? t[f] : f.startsWith("scale") ? 1 : 0]))])),
			slots: Object.fromEntries(Object.entries(p.slots ?? {}).map(([n, a]) => [n, typeof a === "string" ? a : null]))
		}));
	}
	/** Validated controllers: { name, from (pose name or null = setup pose), to (pose name), value }. */
	function readControllers(list) {
		if (!Array.isArray(list)) return [];
		return list.filter((c) => c && typeof c.name === "string" && typeof c.to === "string").map((c) => ({
			name: c.name,
			from: typeof c.from === "string" ? c.from : null,
			to: c.to,
			value: typeof c.value === "number" ? Math.min(1, Math.max(0, c.value)) : 0
		}));
	}
	//#endregion
	//#region src/core/constraints.js
	const DEG$1 = Math.PI / 180;
	const EPSILON = 1e-5;
	const PROPS = [
		"rotate",
		"x",
		"y",
		"scaleX",
		"scaleY",
		"shearY"
	];
	const OFFSET_FIELD = {
		rotate: "rotation",
		x: "x",
		y: "y",
		scaleX: "scaleX",
		scaleY: "scaleY",
		shearY: "shearY"
	};
	const cache = /* @__PURE__ */ new WeakMap();
	/**
	* Transform and path constraints of a skeleton in a solver-friendly form, cached until the
	* constraint data or bone/slot names change.
	*/
	function compileConstraints(sk) {
		const hit = cache.get(sk);
		if (hit && sameSignature(hit.signature, sk)) return hit.list;
		const signature = constraintSignature(sk);
		const list = compile$1(sk);
		cache.set(sk, {
			signature,
			list
		});
		return list;
	}
	/**
	* Values whose change invalidates the compiled list (compared by identity). Renaming bones or
	* slots is not detected: editors call `invalidateConstraints` after changing a skeleton.
	*/
	function constraintSignature(sk) {
		const e = sk.extra ?? {};
		return [
			e.constraints,
			e.transform,
			e.path,
			sk.bones.length,
			sk.slots.length
		];
	}
	function sameSignature(sig, sk) {
		const e = sk.extra ?? {};
		return sig[0] === e.constraints && sig[1] === e.transform && sig[2] === e.path && sig[3] === sk.bones.length && sig[4] === sk.slots.length;
	}
	function compile$1(sk) {
		const boneIndex = new Map(sk.bones.map((b, i) => [b.name, i]));
		const slotIndex = new Map(sk.slots.map((s, i) => [s.name, i]));
		const entries = [];
		for (const e of sk.extra?.constraints ?? []) entries.push({
			data: e.data,
			type: e.data.type,
			order: e.index
		});
		for (const type of [
			"transform",
			"path",
			"physics"
		]) (sk.extra?.[type] ?? []).forEach((data, i) => entries.push({
			data,
			type,
			order: data.order ?? i
		}));
		const out = [];
		for (const { data, type, order } of entries) {
			if (type === "slider") {
				const animation = sk.animations.findIndex((a) => a.name === data.animation);
				const bone = data.bone === void 0 ? null : boneIndex.get(data.bone);
				if (animation < 0 || bone === void 0) continue;
				out.push({
					name: data.name,
					order,
					skinRequired: !!data.skin,
					bones: bone === null ? [] : [bone],
					type,
					animation,
					bone,
					property: data.property ?? "rotate",
					scale: data.scale ?? 1,
					offset: data.offset ?? 0,
					local: !!data.local,
					loop: !!data.loop,
					additive: !!data.additive,
					setup: {
						time: data.time ?? 0,
						mix: data.mix ?? 1
					}
				});
				continue;
			}
			if (type === "physics") {
				const bone = boneIndex.get(data.bone);
				if (bone === void 0) continue;
				out.push({
					name: data.name,
					order,
					skinRequired: !!data.skin,
					bones: [bone],
					type,
					bone,
					...physicsData(data)
				});
				continue;
			}
			const bones = (data.bones ?? []).map((n) => boneIndex.get(n));
			if (!bones.length || bones.some((b) => b === void 0)) continue;
			const base = {
				name: data.name,
				order,
				skinRequired: !!data.skin,
				bones
			};
			if (type === "transform") {
				const source = boneIndex.get(data.source ?? data.target);
				if (source === void 0) continue;
				out.push({
					...base,
					type,
					source,
					...transformData(data)
				});
			} else if (type === "path") {
				const slot = slotIndex.get(data.slot ?? data.target);
				if (slot === void 0) continue;
				out.push({
					...base,
					type,
					slot,
					...pathData(data)
				});
			}
		}
		return out;
	}
	/** Physics values keys can animate, per constraint or for every constraint flagged global. */
	const PHYSICS_VALUES = [
		"inertia",
		"strength",
		"damping",
		"mass",
		"wind",
		"gravity",
		"mix"
	];
	/** Physics settings with their defaults; `setup` holds the values keys can animate. */
	function physicsData(d) {
		const globals = {};
		for (const key of PHYSICS_VALUES) globals[key] = !!d[`${key}Global`];
		return {
			weights: {
				x: d.x ?? 0,
				y: d.y ?? 0,
				rotate: d.rotate ?? 0,
				scaleX: d.scaleX ?? 0,
				shearX: d.shearX ?? 0
			},
			limit: d.limit ?? 5e3,
			fps: d.fps ?? 60,
			globals,
			setup: {
				inertia: d.inertia ?? .5,
				strength: d.strength ?? 100,
				damping: d.damping ?? .85,
				mass: d.mass ?? 1,
				wind: d.wind ?? 0,
				gravity: d.gravity ?? 0,
				mix: d.mix ?? 1
			}
		};
	}
	function transformData(d) {
		const legacy = d.rotateMix !== void 0 || d.translateMix !== void 0 || d.scaleMix !== void 0 || d.shearMix !== void 0;
		const offsets = {};
		for (const p of PROPS) offsets[p] = d[OFFSET_FIELD[p]] ?? 0;
		let mix;
		if (legacy) {
			const t = d.translateMix ?? 1;
			const s = d.scaleMix ?? 1;
			mix = {
				rotate: d.rotateMix ?? 1,
				x: t,
				y: t,
				scaleX: s,
				scaleY: s,
				shearY: d.shearMix ?? 1
			};
		} else {
			const x = d.mixX ?? 1;
			const sx = d.mixScaleX ?? 1;
			mix = {
				rotate: d.mixRotate ?? 1,
				x,
				y: d.mixY ?? x,
				scaleX: sx,
				scaleY: d.mixScaleY ?? sx,
				shearY: d.mixShearY ?? 1
			};
		}
		let props;
		if (d.properties) props = Object.entries(d.properties).filter(([from]) => PROPS.includes(from)).map(([from, p]) => ({
			from,
			offset: p.offset ?? 0,
			to: Object.entries(p.to ?? {}).filter(([to]) => PROPS.includes(to)).map(([to, t]) => ({
				prop: to,
				offset: t.offset ?? 0,
				max: t.max ?? 1,
				scale: t.scale ?? 1
			}))
		}));
		else props = PROPS.map((p) => ({
			from: p,
			offset: 0,
			to: [{
				prop: p,
				offset: 0,
				max: 1,
				scale: 1
			}]
		}));
		const local = !!d.local;
		return {
			offsets,
			mix,
			props,
			localSource: d.localSource ?? local,
			localTarget: d.localTarget ?? local,
			additive: !!(d.additive ?? d.relative),
			clamp: !!d.clamp
		};
	}
	function pathData(d) {
		const legacy = d.rotateMix !== void 0 || d.translateMix !== void 0;
		const x = legacy ? d.translateMix ?? 1 : d.mixX ?? 1;
		return {
			positionMode: d.positionMode ?? "percent",
			spacingMode: d.spacingMode ?? "length",
			rotateMode: d.rotateMode ?? "tangent",
			offsetRotation: d.rotation ?? 0,
			setup: {
				position: d.position ?? 0,
				spacing: d.spacing ?? 0,
				mixRotate: legacy ? d.rotateMix ?? 1 : d.mixRotate ?? 1,
				mixX: x,
				mixY: legacy ? x : d.mixY ?? x
			}
		};
	}
	/** Animatable state of each compiled constraint, at its setup values. */
	function constraintSetupState(list) {
		return list.map((c) => c.type === "transform" ? { mix: { ...c.mix } } : { ...c.setup });
	}
	/** Resets animatable constraint state to the setup values in place. */
	function resetConstraintState(list, states) {
		list.forEach((c, i) => {
			if (c.type === "transform") Object.assign(states[i].mix, c.mix);
			else Object.assign(states[i], c.setup);
		});
	}
	/** Whether a skin-required constraint is active for the skeleton's current skin. */
	function constraintActive(sk, c) {
		if (!c.skinRequired) return true;
		const skin = sk.skin ? sk.findSkin(sk.skin) : null;
		if (!skin) return false;
		const e = skin.extra ?? {};
		return [
			e.constraints,
			e.transform,
			e.path,
			e.physics
		].some((names) => Array.isArray(names) && names.includes(c.name));
	}
	/** Applies the constraint timelines of `anim` at `time` to `states`, blended by `alpha`. */
	function applyConstraintTimelines(list, states, anim, time, alpha) {
		const extra = anim.extra ?? {};
		if (!extra.transform && !extra.path && !extra.physics && !extra.slider) return;
		list.forEach((c, i) => {
			const state = states[i];
			if (c.type === "transform") {
				const keys = extra.transform?.[c.name];
				if (!Array.isArray(keys) || !keys.length) return;
				const values = keys.some((k) => k.rotateMix !== void 0 || k.translateMix !== void 0 || k.scaleMix !== void 0 || k.shearMix !== void 0) ? sampleRaw(keys, time, (k) => {
					const t = k.translateMix ?? 1;
					const s = k.scaleMix ?? 1;
					return [
						k.rotateMix ?? 1,
						t,
						t,
						s,
						s,
						k.shearMix ?? 1
					];
				}) : sampleRaw(keys, time, (k) => {
					const x = k.mixX ?? 1;
					const sx = k.mixScaleX ?? 1;
					return [
						k.mixRotate ?? 1,
						x,
						k.mixY ?? x,
						sx,
						k.mixScaleY ?? sx,
						k.mixShearY ?? 1
					];
				});
				PROPS.forEach((p, j) => state.mix[p] += (values[j] - state.mix[p]) * alpha);
			} else if (c.type === "slider") {
				const t = extra.slider?.[c.name];
				if (!t) return;
				for (const key of ["time", "mix"]) {
					if (!Array.isArray(t[key]) || !t[key].length) continue;
					const [v] = sampleRaw(t[key], time, (k) => [k.value ?? (key === "mix" ? 1 : 0)]);
					state[key] += (v - state[key]) * alpha;
				}
			} else if (c.type === "physics") for (const [source, global] of [[extra.physics?.[c.name], false], [extra.physics?.[""], true]]) {
				if (!source) continue;
				for (const key of PHYSICS_VALUES) {
					const keys = source[key];
					if (!Array.isArray(keys) || !keys.length || global && !c.globals[key]) continue;
					const [v] = sampleRaw(keys, time, (k) => [k.value ?? 0]);
					state[key] += (v - state[key]) * alpha;
				}
			}
			else if (c.type === "path") {
				const t = extra.path?.[c.name];
				if (!t) return;
				if (t.position?.length) {
					const [v] = sampleRaw(t.position, time, (k) => [k.value ?? k.position ?? 0]);
					state.position += (v - state.position) * alpha;
				}
				if (t.spacing?.length) {
					const [v] = sampleRaw(t.spacing, time, (k) => [k.value ?? k.spacing ?? 0]);
					state.spacing += (v - state.spacing) * alpha;
				}
				if (t.mix?.length) {
					const [r, x, y] = sampleRaw(t.mix, time, (k) => k.rotateMix !== void 0 || k.translateMix !== void 0 ? [
						k.rotateMix ?? 1,
						k.translateMix ?? 1,
						k.translateMix ?? 1
					] : [
						k.mixRotate ?? 1,
						k.mixX ?? 1,
						k.mixY ?? k.mixX ?? 1
					]);
					state.mixRotate += (r - state.mixRotate) * alpha;
					state.mixX += (x - state.mixX) * alpha;
					state.mixY += (y - state.mixY) * alpha;
				}
			}
		});
	}
	/**
	* Samples raw keys (as stored in the file) at `time`. `read(key)` returns the key's values.
	* Curves: "stepped", 4.x absolute control points (4 per value), or 3.8 normalized control points.
	*/
	function sampleRaw(keys, time, read) {
		if (time < (keys[0].time ?? 0)) return read(keys[0]);
		let i = 0;
		while (i + 1 < keys.length && (keys[i + 1].time ?? 0) <= time) i++;
		const a = keys[i];
		const b = keys[i + 1];
		const va = read(a);
		if (!b || a.curve === "stepped") return va;
		const vb = read(b);
		const t0 = a.time ?? 0;
		const t1 = b.time ?? 0;
		if (t1 <= t0) return vb;
		const c = a.curve;
		return va.map((v0, j) => {
			const v1 = vb[j];
			if (Array.isArray(c) && c.length >= 4 * (j + 1) && c.length >= 4 * va.length) return bezierAt(t0, v0, c[4 * j], c[4 * j + 1], c[4 * j + 2], c[4 * j + 3], t1, v1, time);
			let u = (time - t0) / (t1 - t0);
			if (typeof c === "number") u = normalizedBezier(c, a.c2 ?? 0, a.c3 ?? 1, a.c4 ?? 1, u);
			else if (Array.isArray(c) && c.length === 4) u = normalizedBezier(c[0], c[1], c[2], c[3], u);
			return v0 + (v1 - v0) * u;
		});
	}
	function cubic(p0, p1, p2, p3, s) {
		const u = 1 - s;
		return u * u * u * p0 + 3 * u * u * s * p1 + 3 * u * s * s * p2 + s * s * s * p3;
	}
	/** Value of an absolute bezier segment from (x0, y0) to (x3, y3) at x. */
	function bezierAt(x0, y0, x1, y1, x2, y2, x3, y3, x) {
		let lo = 0;
		let hi = 1;
		let s = (x - x0) / (x3 - x0);
		for (let k = 0; k < 40; k++) {
			const v = cubic(x0, x1, x2, x3, s);
			if (Math.abs(v - x) < 1e-7) break;
			if (v < x) lo = s;
			else hi = s;
			s = (lo + hi) / 2;
		}
		return cubic(y0, y1, y2, y3, s);
	}
	function normalizedBezier(x1, y1, x2, y2, x) {
		return bezierAt(0, 0, x1, y1, x2, y2, 1, 1, x);
	}
	/** Rotates the linear part of `m` by `deg` degrees. */
	function rotateLinear(m, deg) {
		if (!deg) return;
		const cos = Math.cos(deg * DEG$1);
		const sin = Math.sin(deg * DEG$1);
		const { a, b, c, d } = m;
		m.a = cos * a - sin * b;
		m.b = sin * a + cos * b;
		m.c = cos * c - sin * d;
		m.d = sin * c + cos * d;
	}
	const axisAngle = (x, y) => Math.atan2(y, x) / DEG$1;
	/** Source property values of a transform constraint (world or local). */
	function sourceValues(pose, c) {
		if (c.localSource) {
			const t = pose.applied[c.source];
			return {
				rotate: t.rotation,
				x: t.x,
				y: t.y,
				scaleX: t.scale_x,
				scaleY: t.scale_y,
				shearY: t.shear_y ?? 0
			};
		}
		const s = pose.world[c.source];
		const [x, y] = s.apply([c.offsets.x, c.offsets.y]);
		const xAngle = axisAngle(s.a, s.b);
		return {
			rotate: xAngle,
			x,
			y,
			scaleX: Math.hypot(s.a, s.b),
			scaleY: Math.hypot(s.c, s.d),
			shearY: wrapDegrees(axisAngle(s.c, s.d) - xAngle - 90)
		};
	}
	/** Target property values after the property mapping and offsets. */
	function targetValues(pose, c) {
		const src = sourceValues(pose, c);
		const reflected = !c.localSource && pose.world[c.source].determinant() < 0;
		const out = {};
		for (const p of c.props) {
			const from = src[p.from] - p.offset;
			for (const t of p.to) {
				let v = from * t.scale + t.offset;
				if (c.clamp) v = Math.min(Math.max(v, Math.min(t.offset, t.max)), Math.max(t.offset, t.max));
				let off = !c.localSource && (t.prop === "x" || t.prop === "y") && (p.from === "x" || p.from === "y") ? 0 : c.offsets[t.prop];
				if (reflected && (t.prop === "rotate" || t.prop === "shearY")) off = -off;
				out[t.prop] = (out[t.prop] ?? 0) + v + off;
			}
		}
		return out;
	}
	/** Solves a transform constraint. Returns desired world matrices (world target) or null. */
	function solveTransform(pose, c, state) {
		const mix = state.mix;
		if (!PROPS.some((p) => mix[p] !== 0)) return null;
		const v = targetValues(pose, c);
		if (c.localTarget) {
			for (const b of c.bones) {
				const t = pose.applied[b];
				const m = (p) => v[p] === void 0 ? 0 : mix[p];
				if (c.additive) {
					if (m("rotate")) t.rotation += v.rotate * mix.rotate;
					if (m("x")) t.x += v.x * mix.x;
					if (m("y")) t.y += v.y * mix.y;
					if (m("scaleX")) t.scale_x *= (v.scaleX - 1) * mix.scaleX + 1;
					if (m("scaleY")) t.scale_y *= (v.scaleY - 1) * mix.scaleY + 1;
					if (m("shearY")) t.shear_y = (t.shear_y ?? 0) + v.shearY * mix.shearY;
				} else {
					if (m("rotate")) t.rotation += wrapDegrees(v.rotate - t.rotation) * mix.rotate;
					if (m("x")) t.x += (v.x - t.x) * mix.x;
					if (m("y")) t.y += (v.y - t.y) * mix.y;
					if (m("scaleX")) t.scale_x += (v.scaleX - t.scale_x) * mix.scaleX;
					if (m("scaleY")) t.scale_y += (v.scaleY - t.scale_y) * mix.scaleY;
					if (m("shearY")) t.shear_y = (t.shear_y ?? 0) + wrapDegrees(v.shearY - (t.shear_y ?? 0)) * mix.shearY;
				}
			}
			return { local: c.bones };
		}
		const desired = /* @__PURE__ */ new Map();
		for (const b of c.bones) {
			const m = pose.world[b].clone();
			if (v.rotate !== void 0 && mix.rotate) rotateLinear(m, (c.additive ? v.rotate : wrapDegrees(v.rotate - axisAngle(m.a, m.b))) * mix.rotate);
			if (v.x !== void 0 && mix.x) m.tx += c.additive ? v.x * mix.x : (v.x - m.tx) * mix.x;
			if (v.y !== void 0 && mix.y) m.ty += c.additive ? v.y * mix.y : (v.y - m.ty) * mix.y;
			const scaleAxis = (value, mixValue, ax, ay) => {
				const s = Math.hypot(m[ax], m[ay]);
				if (s < EPSILON) return;
				const f = c.additive ? (value - 1) * mixValue + 1 : (s + (value - s) * mixValue) / s;
				m[ax] *= f;
				m[ay] *= f;
			};
			if (v.scaleX !== void 0 && mix.scaleX) scaleAxis(v.scaleX, mix.scaleX, "a", "b");
			if (v.scaleY !== void 0 && mix.scaleY) scaleAxis(v.scaleY, mix.scaleY, "c", "d");
			if (v.shearY !== void 0 && mix.shearY) {
				const xAngle = axisAngle(m.a, m.b);
				const gap = wrapDegrees(axisAngle(m.c, m.d) - xAngle);
				const want = c.additive ? gap + v.shearY * mix.shearY : gap + wrapDegrees(90 + v.shearY - gap) * mix.shearY;
				const len = Math.hypot(m.c, m.d);
				m.c = Math.cos((xAngle + want) * DEG$1) * len;
				m.d = Math.sin((xAngle + want) * DEG$1) * len;
			}
			desired.set(b, m);
		}
		return { world: desired };
	}
	/** Solves a path constraint. Returns desired world matrices, or null when it has no effect. */
	function solvePath(sk, pose, c, state) {
		const { mixRotate, mixX, mixY } = state;
		if (mixRotate === 0 && mixX === 0 && mixY === 0) return null;
		const att = pose.slotAttachment(sk, c.slot);
		if (!att || att.type !== "path") return null;
		const path = buildPath(pose.worldVertices(sk, c.slot, att), att);
		if (!path) return null;
		const n = c.bones.length;
		const tangents = c.rotateMode === "tangent";
		const chainScale = c.rotateMode === "chainScale";
		const count = tangents ? n : n + 1;
		const lengths = c.bones.map((b) => sk.bones[b].length * Math.hypot(pose.world[b].a, pose.world[b].b));
		const spaces = new Array(count).fill(0);
		const percentSpacing = c.spacingMode === "percent";
		for (let i = 0; i < count - 1; i++) {
			const len = lengths[i];
			switch (c.spacingMode) {
				case "percent":
				case "fixed":
					spaces[i + 1] = state.spacing;
					break;
				case "proportional":
					spaces[i + 1] = len;
					break;
				default: spaces[i + 1] = len < EPSILON ? 0 : len + state.spacing;
			}
		}
		if (c.spacingMode === "proportional") {
			const sum = spaces.reduce((s, v) => s + v, 0);
			if (sum > EPSILON) for (let i = 1; i < count; i++) spaces[i] *= path.length * (1 - Math.min(1, state.spacing)) / sum;
		}
		let position = state.position;
		if (c.positionMode === "percent") position *= path.length;
		const points = [];
		let p = position;
		for (let i = 0; i < count; i++) {
			p += percentSpacing ? spaces[i] * path.length : spaces[i];
			points.push(path.at(p));
		}
		const desired = /* @__PURE__ */ new Map();
		const reflect = (m) => m.determinant() < 0 ? -1 : 1;
		for (let i = 0; i < n; i++) {
			const b = c.bones[i];
			const m = pose.world[b].clone();
			const [x, y, angle] = points[i];
			m.tx += (x - m.tx) * mixX;
			m.ty += (y - m.ty) * mixY;
			if (mixRotate > 0) {
				let r;
				if (tangents) r = angle;
				else {
					const [nx, ny] = points[i + 1];
					const dx = nx - m.tx;
					const dy = ny - m.ty;
					if (chainScale && lengths[i] >= EPSILON) {
						const s = (Math.hypot(dx, dy) / lengths[i] - 1) * mixRotate + 1;
						m.a *= s;
						m.b *= s;
					}
					r = Math.hypot(dx, dy) > EPSILON ? axisAngle(dx, dy) : angle;
				}
				r = wrapDegrees(r - axisAngle(m.a, m.b) + c.offsetRotation * reflect(m));
				rotateLinear(m, r * mixRotate);
			}
			desired.set(b, m);
		}
		return { world: desired };
	}
	/**
	* A path from world vertices laid out as [in-handle, point, out-handle] per path point. Returns
	* { length, at(distance) -> [x, y, tangent degrees] }.
	*/
	function buildPath(v, att) {
		const pointCount = Math.floor(v.length / 6);
		if (pointCount < 2 && !(att.closed && pointCount >= 1)) return null;
		const curves = [];
		const curveCount = att.closed ? pointCount : pointCount - 1;
		for (let i = 0; i < curveCount; i++) {
			const o = 6 * i;
			const next = att.closed && i === pointCount - 1 ? 0 : o + 6;
			curves.push([
				v[o + 2],
				v[o + 3],
				v[o + 4],
				v[o + 5],
				v[next],
				v[next + 1],
				v[next + 2],
				v[next + 3]
			]);
		}
		const SEGMENTS = 16;
		const tables = curves.map((cv) => {
			const t = [0];
			let [px, py] = [cv[0], cv[1]];
			for (let s = 1; s <= SEGMENTS; s++) {
				const u = s / SEGMENTS;
				const x = cubic(cv[0], cv[2], cv[4], cv[6], u);
				const y = cubic(cv[1], cv[3], cv[5], cv[7], u);
				t.push(t[s - 1] + Math.hypot(x - px, y - py));
				[px, py] = [x, y];
			}
			return t;
		});
		const ends = [];
		if (att.constantSpeed || !att.lengths?.length) {
			let sum = 0;
			for (const t of tables) ends.push(sum += t[SEGMENTS]);
		} else for (let i = 0; i < curveCount; i++) ends.push(att.lengths[i] ?? ends[i - 1] ?? 0);
		const length = ends[ends.length - 1] ?? 0;
		if (length < EPSILON) return null;
		const evaluate = (i, u) => {
			const cv = curves[i];
			const x = cubic(cv[0], cv[2], cv[4], cv[6], u);
			const y = cubic(cv[1], cv[3], cv[5], cv[7], u);
			const d = (p0, p1, p2, p3) => 3 * (1 - u) * (1 - u) * (p1 - p0) + 6 * (1 - u) * u * (p2 - p1) + 3 * u * u * (p3 - p2);
			let dx = d(cv[0], cv[2], cv[4], cv[6]);
			let dy = d(cv[1], cv[3], cv[5], cv[7]);
			if (Math.hypot(dx, dy) < EPSILON) [dx, dy] = [cv[6] - cv[0], cv[7] - cv[1]];
			return [
				x,
				y,
				axisAngle(dx, dy)
			];
		};
		const at = (dist) => {
			if (att.closed) {
				dist %= length;
				if (dist < 0) dist += length;
			} else if (dist < 0) {
				const cv = curves[0];
				const ang = axisAngle(cv[2] - cv[0], cv[3] - cv[1]);
				return [
					cv[0] + Math.cos(ang * DEG$1) * dist,
					cv[1] + Math.sin(ang * DEG$1) * dist,
					ang
				];
			} else if (dist > length) {
				const cv = curves[curves.length - 1];
				const ang = axisAngle(cv[6] - cv[4], cv[7] - cv[5]);
				const over = dist - length;
				return [
					cv[6] + Math.cos(ang * DEG$1) * over,
					cv[7] + Math.sin(ang * DEG$1) * over,
					ang
				];
			}
			let i = 0;
			while (i < ends.length - 1 && dist > ends[i]) i++;
			const start = i > 0 ? ends[i - 1] : 0;
			const span = ends[i] - start;
			const f = span > EPSILON ? (dist - start) / span : 0;
			if (!(att.constantSpeed || !att.lengths?.length)) return evaluate(i, f);
			const t = tables[i];
			const target = f * t[SEGMENTS];
			let s = 1;
			while (s < SEGMENTS && t[s] < target) s++;
			const segLen = t[s] - t[s - 1];
			const u = (s - 1 + (segLen > EPSILON ? (target - t[s - 1]) / segLen : 0)) / SEGMENTS;
			return evaluate(i, u);
		};
		return {
			length,
			at
		};
	}
	/** Wind and gravity values are scaled by this to accelerations in skeleton units per second². */
	const FORCE_SCALE = 100;
	/** Tip distance used for rotation, scale and shear of bones without a length. */
	const MIN_TIP = 10;
	/**
	* Simulates a physics constraint. The bone's origin and tip each follow the animated pose through
	* a damped spring: when the animated bone moves, `inertia` of the movement is left behind as an
	* offset that `strength` pulls back, with `damping` as the velocity kept per 1/60 s, `limit`
	* as the top speed and wind (+X) and gravity (-Y) as constant forces. The origin offset moves
	* the bone (x, y weights); the tip offset rotates it (rotate), stretches it (scaleX) and tilts
	* its X axis (shearX). `sim` is the persistent state; `delta` the seconds to simulate (0 =
	* only apply the current offsets).
	*/
	function solvePhysics(sk, pose, c, state, sim, delta) {
		const w = c.weights;
		const mix = state.mix;
		const m = pose.world[c.bone];
		const ps = pose.placement ? Math.sqrt(Math.abs(pose.placement.determinant())) || 1 : 1;
		const axis = Math.hypot(m.a, m.b) || 1;
		const len = Math.max(MIN_TIP, sk.bones[c.bone].length * axis / ps);
		const origin = [m.tx / ps, m.ty / ps];
		const tip = [origin[0] + m.a / axis * len, origin[1] + m.b / axis * len];
		if (!sim.ready) Object.assign(sim, {
			ready: true,
			rest: 0,
			o: [0, 0],
			ov: [0, 0],
			t: [0, 0],
			tv: [0, 0],
			lastOrigin: origin,
			lastTip: tip
		});
		if (delta > 0) {
			const step = 1 / Math.max(1, c.fps);
			sim.rest += delta;
			let steps = Math.floor(sim.rest / step);
			sim.rest -= steps * step;
			steps = Math.min(steps, Math.max(1, c.fps));
			if (steps > 0) {
				for (let k = 0; k < 2; k++) {
					sim.o[k] -= (origin[k] - sim.lastOrigin[k]) * state.inertia;
					sim.t[k] -= (tip[k] - sim.lastTip[k]) * state.inertia;
				}
				const massInv = state.mass > 0 ? 1 / state.mass : 1;
				const keep = Math.pow(Math.min(1, Math.max(0, state.damping)), 60 * step);
				const force = [state.wind * FORCE_SCALE, -state.gravity * FORCE_SCALE];
				for (let n = 0; n < steps; n++) for (const [p, v] of [[sim.o, sim.ov], [sim.t, sim.tv]]) {
					for (let k = 0; k < 2; k++) v[k] = (v[k] + (force[k] - state.strength * p[k]) * massInv * step) * keep;
					const speed = Math.hypot(v[0], v[1]);
					if (speed > c.limit) {
						v[0] *= c.limit / speed;
						v[1] *= c.limit / speed;
					}
					p[0] += v[0] * step;
					p[1] += v[1] * step;
				}
				sim.lastOrigin = origin;
				sim.lastTip = tip;
			}
		}
		if (mix === 0) return null;
		const out = m.clone();
		out.tx += sim.o[0] * w.x * mix * ps;
		out.ty += sim.o[1] * w.y * mix * ps;
		if (w.rotate || w.scaleX || w.shearX) {
			const from = [tip[0] - origin[0], tip[1] - origin[1]];
			const to = [from[0] + sim.t[0], from[1] + sim.t[1]];
			const angle = wrapDegrees(axisAngle(to[0], to[1]) - axisAngle(from[0], from[1]));
			rotateLinear(out, angle * w.rotate * mix);
			if (w.shearX) {
				const r = angle * w.shearX * mix * DEG$1;
				const [a, b] = [out.a, out.b];
				out.a = a * Math.cos(r) - b * Math.sin(r);
				out.b = a * Math.sin(r) + b * Math.cos(r);
			}
			if (w.scaleX) {
				const f = (Math.hypot(to[0], to[1]) / len - 1) * w.scaleX * mix + 1;
				out.a *= f;
				out.b *= f;
			}
		}
		return { world: /* @__PURE__ */ new Map([[c.bone, out]]) };
	}
	/**
	* Slider constraint: poses the skeleton with an animation whose time comes from a bone property
	* (value x scale + offset; the bone's local value when `local`) or, without a bone, from the
	* constraint's own time. The animation is applied over the current pose with the constraint's mix.
	*/
	function solveSlider(sk, pose, c, state) {
		const anim = sk.animations[c.animation];
		if (!anim || state.mix <= 0) return null;
		let time = state.time;
		if (c.bone !== null) time = (c.local ? localProperty(pose.applied[c.bone], c.property) : worldProperty(pose.world[c.bone], c.property)) * c.scale + c.offset;
		const d = anim.duration;
		if (d > 0) time = c.loop ? (time % d + d) % d : Math.min(d, Math.max(0, time));
		const local = pose.local;
		pose.local = pose.applied;
		try {
			pose.apply(sk, anim, time, Math.min(1, state.mix));
		} finally {
			pose.local = local;
		}
		return { all: true };
	}
	function localProperty(t, property) {
		switch (property) {
			case "x": return t.x;
			case "y": return t.y;
			case "scaleX": return t.scale_x;
			case "scaleY": return t.scale_y;
			case "shearY": return t.shear_y ?? 0;
			default: return t.rotation;
		}
	}
	function worldProperty(m, property) {
		switch (property) {
			case "x": return m.tx;
			case "y": return m.ty;
			case "scaleX": return Math.hypot(m.a, m.b);
			case "scaleY": return Math.hypot(m.c, m.d);
			case "shearY": return wrapDegrees(axisAngle(m.c, m.d) - axisAngle(m.a, m.b) - 90);
			default: return axisAngle(m.a, m.b);
		}
	}
	//#endregion
	//#region src/core/sequence.js
	/** Name of frame `index` (0-based) of a sequence attachment. */
	function sequenceFrameName(att, index) {
		const s = att.sequence;
		const start = s.start ?? 1;
		const digits = s.digits ?? 0;
		const count = Math.max(1, s.count ?? 1);
		const i = Math.min(count - 1, Math.max(0, index | 0));
		return `${att.image ?? att.name}${String(start + i).padStart(digits, "0")}`;
	}
	/** Frame shown when no key sets one. */
	function sequenceSetupIndex(att) {
		return att.sequence?.setup ?? 0;
	}
	/**
	* Frame for sequence keys at `time`. Keys are { time, mode, index, delay } with mode one of hold,
	* once, loop, pingpong and their Reverse variants (frames counted from the last one); a key
	* without a delay keeps the previous key's. Returns null before the first key.
	*/
	function sequenceIndexAt(keys, time, count) {
		let k = -1;
		let delay = 0;
		for (let i = 0; i < keys.length && (keys[i].time ?? 0) <= time; i++) {
			k = i;
			delay = keys[i].delay ?? delay;
		}
		if (k < 0) return null;
		const key = keys[k];
		const mode = key.mode ?? "hold";
		const index = key.index ?? 0;
		if (mode === "hold" || count <= 1) return Math.min(count - 1, Math.max(0, index));
		const steps = delay > 0 ? Math.floor((time - (key.time ?? 0)) / delay + 1e-6) : 0;
		const reverse = mode.endsWith("Reverse");
		const base = mode.replace("Reverse", "");
		let f = index + steps;
		if (base === "once") f = Math.min(f, count - 1);
		else if (base === "loop") f %= count;
		else if (base === "pingpong") {
			const period = 2 * (count - 1);
			f %= period;
			if (f >= count) f = period - f;
		}
		return reverse ? count - 1 - f : f;
	}
	//#endregion
	//#region src/core/pose.js
	const DEG = Math.PI / 180;
	const angleOf = (v) => Math.atan2(v[1], v[0]) / DEG;
	const sub = (a, b) => [a[0] - b[0], a[1] - b[1]];
	const len = (v) => Math.hypot(v[0], v[1]);
	/** Scratch matrix for local transforms while computing world transforms. */
	const LOCAL = new Affine();
	/**
	* A mutable pose for a skeleton. Create it with `new Pose(skeleton)`, apply animations, then
	* call `updateWorld` before reading world transforms or vertices.
	*
	* `local` holds the animated local transforms; `applied` holds them after constraints and is
	* what `world` is computed from.
	*/
	var Pose = class {
		constructor(sk) {
			this.applied = [];
			this.world = [];
			this.constraintList = null;
			/**
			* Physics simulation state by constraint name. It survives `reset`: keep the pose (or share
			* this map between poses) to simulate over time, and clear it with `resetPhysics`.
			*/
			this.physics = /* @__PURE__ */ new Map();
			/** Seconds of physics to simulate in the next `updateWorld` (0 = only apply offsets). */
			this.physicsDelta = 0;
			/**
			* Where the whole skeleton sits in a larger space (an Affine applied above its root bones), as
			* when a character is an actor in a scene; null = at the origin. Constraints and physics work in
			* the placed space, so an actor walking across a scene swings its hair.
			*/
			this.placement = null;
			this.setToSetup(sk);
		}
		/** Resets everything to the setup pose and recomputes world transforms. */
		setToSetup(sk) {
			this.reset(sk);
			this.updateWorld(sk);
		}
		/**
		* Resets local state to the setup pose without computing world transforms (call
		* `updateWorld` after applying animations). Reuses this pose's storage.
		*/
		reset(sk) {
			const bones = sk.bones;
			const slots = sk.slots;
			if (!this.local || this.local.length !== bones.length) {
				this.local = bones.map((b) => cloneTransform(b.setup));
				this.inherit = bones.map((b) => b.inherit ?? "normal");
			} else for (let i = 0; i < bones.length; i++) {
				copyTransform(bones[i].setup, this.local[i]);
				this.inherit[i] = bones[i].inherit ?? "normal";
			}
			if (!this.attachment || this.attachment.length !== slots.length) {
				this.attachment = slots.map((s) => s.attachment);
				this.color = slots.map((s) => s.color.slice());
				this.dark = slots.map((s) => s.dark ? s.dark.slice() : null);
				this.drawOrder = slots.map((_, i) => i);
				this.sequence = slots.map(() => -1);
			} else for (let i = 0; i < slots.length; i++) {
				const s = slots[i];
				this.attachment[i] = s.attachment;
				this.sequence[i] = -1;
				const color = this.color[i];
				for (let k = 0; k < 4; k++) color[k] = s.color[k];
				if (s.dark) {
					const dark = this.dark[i] ?? (this.dark[i] = [
						0,
						0,
						0
					]);
					for (let k = 0; k < 3; k++) dark[k] = s.dark[k];
				} else this.dark[i] = null;
				this.drawOrder[i] = i;
			}
			/** Deform deltas keyed by `${slot}/${attachment name}`. */
			if (this.deform) this.deform.clear();
			else this.deform = /* @__PURE__ */ new Map();
			if (!this.ik || this.ik.length !== sk.ik.length) this.ik = sk.ik.map(() => ({}));
			sk.ik.forEach((c, i) => {
				const s = this.ik[i];
				s.mix = c.mix;
				s.softness = c.softness;
				s.bendPositive = c.bendPositive;
				s.compress = c.compress;
				s.stretch = c.stretch;
			});
			resetConstraintState(this.ensureConstraints(sk), this.constraintState);
		}
		/** Transform and path constraints of `sk`, with their animated state reset when they change. */
		ensureConstraints(sk) {
			const list = compileConstraints(sk);
			if (list !== this.constraintList) {
				this.constraintList = list;
				this.constraintState = constraintSetupState(list);
			}
			return list;
		}
		/** Applies `anim` at `time` on top of the current pose, blended by `alpha` (1 = fully). */
		apply(sk, anim, time, alpha) {
			const hold = alpha >= .5;
			for (const t of anim.bones) {
				const bone = sk.bones[t.bone];
				if (!bone) continue;
				const setup = bone.setup;
				const L = this.local[t.bone];
				let { x, y, rotation, scale_x: sx, scale_y: sy, shear_x: hx, shear_y: hy } = L;
				const has = (keys) => keys !== void 0 && keys.length > 0;
				if (has(t.rotate)) rotation = setup.rotation + sampleComponent(t.rotate, time, 0);
				if (has(t.translate)) {
					x = setup.x + sampleComponent(t.translate, time, 0);
					y = setup.y + sampleComponent(t.translate, time, 1);
				}
				if (has(t.translateX)) x = setup.x + sampleComponent(t.translateX, time, 0);
				if (has(t.translateY)) y = setup.y + sampleComponent(t.translateY, time, 0);
				if (has(t.scale)) {
					sx = setup.scale_x * sampleComponent(t.scale, time, 0);
					sy = setup.scale_y * sampleComponent(t.scale, time, 1);
				}
				if (has(t.scaleX)) sx = setup.scale_x * sampleComponent(t.scaleX, time, 0);
				if (has(t.scaleY)) sy = setup.scale_y * sampleComponent(t.scaleY, time, 0);
				if (has(t.shear)) {
					hx = (setup.shear_x ?? 0) + sampleComponent(t.shear, time, 0);
					hy = (setup.shear_y ?? 0) + sampleComponent(t.shear, time, 1);
				}
				if (has(t.shearX)) hx = (setup.shear_x ?? 0) + sampleComponent(t.shearX, time, 0);
				if (has(t.shearY)) hy = (setup.shear_y ?? 0) + sampleComponent(t.shearY, time, 0);
				if (hold && has(t.inherit)) this.inherit[t.bone] = sample(t.inherit, time);
				if (alpha >= 1) {
					L.x = x;
					L.y = y;
					L.rotation = rotation;
					L.scale_x = sx;
					L.scale_y = sy;
					L.shear_x = hx;
					L.shear_y = hy;
				} else {
					L.x = lerp(L.x, x, alpha);
					L.y = lerp(L.y, y, alpha);
					L.rotation = lerp(L.rotation, rotation, alpha);
					L.scale_x = lerp(L.scale_x, sx, alpha);
					L.scale_y = lerp(L.scale_y, sy, alpha);
					L.shear_x = lerp(L.shear_x ?? 0, hx ?? 0, alpha);
					L.shear_y = lerp(L.shear_y ?? 0, hy ?? 0, alpha);
				}
			}
			for (const t of anim.slots) {
				const i = t.slot;
				if (i >= this.attachment.length) continue;
				let s;
				if (hold && (s = sample(t.attachment, time)) !== void 0) this.attachment[i] = s;
				const color = this.color[i].slice();
				let dark = this.dark[i] ? this.dark[i].slice() : null;
				if ((s = sample(t.color, time)) !== void 0) color.splice(0, 4, ...s);
				if ((s = sample(t.rgb, time)) !== void 0) color.splice(0, 3, ...s);
				if ((s = sample(t.alpha, time)) !== void 0) color[3] = s;
				if ((s = sample(t.rgba2, time)) !== void 0) {
					color.splice(0, 4, ...s.slice(0, 4));
					dark = s.slice(4, 7);
				}
				if ((s = sample(t.rgb2, time)) !== void 0) {
					color.splice(0, 3, ...s.slice(0, 3));
					dark = s.slice(3, 6);
				}
				const current = this.color[i];
				for (let k = 0; k < 4; k++) current[k] = lerp(current[k], color[k], alpha);
				if (dark) this.dark[i] = (this.dark[i] ?? dark).map((c, k) => lerp(c, dark[k], alpha));
			}
			for (const t of anim.deform) {
				if (!t.keys.length) continue;
				const att = sk.slots[t.slot] && sk.attachment(t.slot, t.attachment, t.skin ?? sk.skin);
				if (!att) continue;
				const source = sk.meshSource(t.slot, att) ?? att;
				const deltas = sampleDeform(t.keys, time, deformLength(source));
				const key = `${t.slot}/${t.attachment}`;
				const prev = this.deform.get(key);
				this.deform.set(key, prev && alpha < 1 ? prev.map((p, j) => lerp(p, deltas[j], alpha)) : deltas);
			}
			if (hold && anim.extra?.attachments) for (const [skin, slots] of Object.entries(anim.extra.attachments)) for (const [slotName, atts] of Object.entries(slots)) {
				const slot = sk.slots.findIndex((s) => s.name === slotName);
				if (slot < 0) continue;
				for (const [name, timelines] of Object.entries(atts)) {
					if (!Array.isArray(timelines.sequence) || this.attachment[slot] !== name) continue;
					const att = sk.attachment(slot, name, skin === "default" ? null : skin) ?? sk.attachment(slot, name);
					if (!att?.sequence) continue;
					const index = sequenceIndexAt(timelines.sequence, time, att.sequence.count ?? 1);
					if (index !== null) this.sequence[slot] = index;
				}
			}
			if (hold && anim.drawOrder.length) {
				const i = keyIndexAt(anim.drawOrder, time);
				if (i >= 0) this.drawOrder = applyDrawOrder(sk.slots.length, anim.drawOrder[i].value);
			}
			applyConstraintTimelines(this.ensureConstraints(sk), this.constraintState, anim, time, alpha);
			for (const t of anim.ik) {
				const state = this.ik[t.constraint];
				if (!state) continue;
				const i = keyIndexAt(t.keys, time);
				if (i < 0) continue;
				const a = t.keys[i];
				const b = t.keys[i + 1];
				const frac = b && b.time > a.time && a.curve !== "stepped" ? (time - a.time) / (b.time - a.time) : 0;
				const num = (field, def) => {
					const va = a.value[field] ?? def;
					return lerp(va, b ? b.value[field] ?? def : va, frac);
				};
				state.mix = lerp(state.mix, num("mix", 1), alpha);
				state.softness = lerp(state.softness, num("softness", 0), alpha);
				if (hold) {
					state.bendPositive = a.value.bendPositive ?? true;
					state.compress = a.value.compress ?? false;
					state.stretch = a.value.stretch ?? false;
				}
			}
		}
		/** Recomputes world transforms from local transforms, then applies constraints in order. */
		updateWorld(sk) {
			const n = this.local.length;
			for (let i = 0; i < n; i++) this.applied[i] = this.applied[i] ? copyTransform(this.local[i], this.applied[i]) : cloneTransform(this.local[i]);
			this.applied.length = n;
			this.computeWorld(sk);
			const list = this.ensureConstraints(sk);
			const delta = this.physicsDelta;
			this.physicsDelta = 0;
			const steps = [...sk.ik.map((c, i) => ({
				order: c.order,
				ik: i
			})), ...list.map((c, i) => ({
				order: c.order,
				other: i
			}))];
			steps.sort((x, y) => x.order - y.order);
			for (const step of steps) {
				if (step.ik !== void 0) {
					const c = sk.ik[step.ik];
					if (c.skinRequired && !this.skinActive(sk, (skin) => skin.ik.includes(step.ik))) continue;
					this.solveIk(sk, c, this.ik[step.ik]);
					continue;
				}
				const c = list[step.other];
				if (!constraintActive(sk, c)) continue;
				const state = this.constraintState[step.other];
				let result;
				if (c.type === "transform") result = solveTransform(this, c, state);
				else if (c.type === "path") result = solvePath(sk, this, c, state);
				else if (c.type === "slider") result = solveSlider(sk, this, c, state);
				else {
					let sim = this.physics.get(c.name);
					if (!sim) this.physics.set(c.name, sim = {});
					result = solvePhysics(sk, this, c, state, sim, delta);
				}
				if (result?.all) this.computeWorld(sk);
				else if (result?.world) this.setWorlds(sk, result.world);
				else if (result?.local) for (const b of result.local) this.updateBranch(sk, b);
			}
		}
		/** Clears physics so every simulated bone starts again from its animated pose. */
		resetPhysics() {
			this.physics.clear();
		}
		/**
		* Sets the world transforms of some bones (a map of bone -> Affine), updating their applied
		* local transforms to match and moving their descendants along.
		*/
		setWorlds(sk, desired) {
			const dirty = this.dirtyFlags(sk);
			const bones = sk.bones;
			let first = bones.length;
			for (const b of desired.keys()) first = Math.min(first, b);
			for (let i = first; i < bones.length; i++) {
				const p = bones[i].parent;
				const want = desired.get(i);
				if (want) {
					this.applied[i] = p === null && this.placement ? localFromWorld(this.placement, want, "normal") : localFromWorld(p === null ? null : this.world[p], want, this.inherit[i]);
					this.world[i] = want;
					dirty[i] = 1;
				} else if (p !== null && dirty[p]) {
					this.updateBone(sk, i);
					dirty[i] = 1;
				}
			}
		}
		/** Cleared per-bone flags, reused between calls. */
		dirtyFlags(sk) {
			const n = sk.bones.length;
			if (!this.dirty || this.dirty.length !== n) this.dirty = new Uint8Array(n);
			else this.dirty.fill(0);
			return this.dirty;
		}
		/** Recomputes the world transform of `root` and its descendants (parents precede children). */
		updateBranch(sk, root) {
			const dirty = this.dirtyFlags(sk);
			const bones = sk.bones;
			dirty[root] = 1;
			this.updateBone(sk, root);
			for (let i = root + 1; i < bones.length; i++) {
				const p = bones[i].parent;
				if (p !== null && dirty[p]) {
					dirty[i] = 1;
					this.updateBone(sk, i);
				}
			}
		}
		/** Recomputes one bone's world transform from its applied local transform, in place. */
		updateBone(sk, i) {
			const p = sk.bones[i].parent;
			const w = this.world[i] ?? (this.world[i] = new Affine());
			if (p === null) {
				if (this.placement) Affine.multiply(this.placement, toAffine(this.applied[i], LOCAL), w);
				else toAffine(this.applied[i], w);
			} else inheritWorld(this.world[p], toAffine(this.applied[i], LOCAL), this.inherit[i], w);
		}
		skinActive(sk, has) {
			const skin = sk.skin ? sk.findSkin(sk.skin) : null;
			return !!skin && has(skin);
		}
		computeWorld(sk) {
			this.world.length = sk.bones.length;
			for (let i = 0; i < sk.bones.length; i++) this.updateBone(sk, i);
		}
		/** Rotates (and optionally stretches) the constrained bones so the chain reaches the target. */
		solveIk(sk, c, state) {
			const mix = state.mix;
			if (mix <= 0 || !c.bones.length) return;
			const target = this.world[c.target].apply([0, 0]);
			const parentSign = (b) => {
				const p = sk.bones[b].parent;
				return p !== null && this.world[p].determinant() < 0 ? -1 : 1;
			};
			const aim = (b, from, tip) => {
				const delta = wrapDegrees(angleOf(sub(target, from)) - angleOf(sub(tip, from)));
				this.applied[b].rotation += delta * mix * parentSign(b);
			};
			if (c.bones.length === 1) {
				const b = c.bones[0];
				const w = this.world[b];
				const origin = w.apply([0, 0]);
				aim(b, origin, w.apply([1, 0]));
				const boneLen = sk.bones[b].length * len([w.a, w.b]);
				const dist = len(sub(target, origin));
				if (boneLen > 1e-4 && (state.compress && dist < boneLen || state.stretch && dist > boneLen)) {
					const s = (dist / boneLen - 1) * mix + 1;
					this.applied[b].scale_x *= s;
					if (c.uniform) this.applied[b].scale_y *= s;
				}
				this.updateBranch(sk, b);
				return;
			}
			const [p, ch] = c.bones;
			let P = this.world[p].apply([0, 0]);
			let C = this.world[ch].apply([0, 0]);
			const tip = this.world[ch].apply([sk.bones[ch].length, 0]);
			const a = len(sub(C, P));
			const bLen = len(sub(tip, C));
			if (a < 1e-4 || bLen < 1e-4) {
				aim(p, P, C.some((v, k) => v !== P[k]) ? C : this.world[p].apply([1, 0]));
				this.updateBranch(sk, p);
				return;
			}
			let d = len(sub(target, P));
			if (state.stretch && d > a + bLen) {
				const s = (d / (a + bLen) - 1) * mix + 1;
				this.applied[p].scale_x *= s;
				if (c.uniform) this.applied[p].scale_y *= s;
				this.updateBranch(sk, p);
				P = this.world[p].apply([0, 0]);
				C = this.world[ch].apply([0, 0]);
				return this.finishTwoBone(sk, p, ch, target, mix, state, parentSign);
			}
			const soft = state.softness;
			if (soft > 0 && d > a + bLen - soft) d = a + bLen - soft * Math.exp(-(d - (a + bLen - soft)) / soft);
			d = Math.min(Math.max(d, Math.abs(a - bLen) + 1e-6), a + bLen - 1e-6);
			const cosA = Math.min(1, Math.max(-1, (a * a + d * d - bLen * bLen) / (2 * a * d)));
			const A = Math.acos(cosA) / DEG;
			const bend = (state.bendPositive ? 1 : -1) * (this.world[p].determinant() < 0 ? -1 : 1);
			const delta = wrapDegrees(angleOf(sub(target, P)) - bend * A - angleOf(sub(C, P)));
			this.applied[p].rotation += delta * mix * parentSign(p);
			this.updateBranch(sk, p);
			this.finishTwoBone(sk, p, ch, target, mix, state, parentSign);
		}
		finishTwoBone(sk, p, ch, target, mix, state, parentSign) {
			const C = this.world[ch].apply([0, 0]);
			const tip = this.world[ch].apply([Math.max(sk.bones[ch].length, .001), 0]);
			const delta = wrapDegrees(angleOf(sub(target, C)) - angleOf(sub(tip, C)));
			this.applied[ch].rotation += delta * mix * parentSign(ch);
			this.updateBranch(sk, ch);
		}
		/** Image an attachment shows in a slot: its image, or the current frame of its sequence. */
		imageOf(slot, att) {
			if (!att.sequence) return att.image ?? att.name;
			const index = this.sequence?.[slot] ?? -1;
			return sequenceFrameName(att, index >= 0 ? index : sequenceSetupIndex(att));
		}
		/** World transform of a region or point attachment. */
		attachmentWorld(sk, slot, att) {
			return this.world[sk.slots[slot].bone].mul(toAffine(att.offset));
		}
		/** The attachment currently shown in a slot, resolved through the active skin. */
		slotAttachment(sk, slot) {
			return sk.attachment(slot, this.attachment[slot]);
		}
		/** World positions of a mesh-like attachment's vertices as a flat [x, y, ...] array. */
		worldVertices(sk, slot, att) {
			const source = sk.meshSource(slot, att);
			if (!source) return [];
			const deformKey = att.type === "linkedmesh" && att.deform ? `${slot}/${att.parent}` : `${slot}/${att.name}`;
			const deform = this.deform.get(deformKey);
			const out = [];
			if (source.weights) {
				let k = 0;
				for (const v of source.weights) {
					let x = 0;
					let y = 0;
					for (const w of v) {
						const bx = w.x + (deform ? deform[k] : 0);
						const by = w.y + (deform ? deform[k + 1] : 0);
						k += 2;
						const m = this.world[w.bone];
						x += (m.a * bx + m.c * by + m.tx) * w.weight;
						y += (m.b * bx + m.d * by + m.ty) * w.weight;
					}
					out.push(x, y);
				}
			} else {
				const m = this.world[sk.slots[slot].bone];
				const verts = source.vertices ?? [];
				for (let i = 0; i + 1 < verts.length; i += 2) {
					const vx = verts[i] + (deform ? deform[i] : 0);
					const vy = verts[i + 1] + (deform ? deform[i + 1] : 0);
					out.push(m.a * vx + m.c * vy + m.tx, m.b * vx + m.d * vy + m.ty);
				}
			}
			return out;
		}
		/**
		* Visible drawables in draw order. Regions: { kind: 'region', slot, attachment, positions,
		* uvs, color, blend } with positions/UVs in TL, TR, BR, BL order. Meshes: { kind: 'mesh', ...,
		* positions (world vertex pairs), uvs (normalized, per vertex), triangles }.
		*/
		quads(sk) {
			const out = [];
			for (const i of this.drawOrder) {
				const slot = sk.slots[i];
				if (!slot) continue;
				const att = this.slotAttachment(sk, i);
				if (!att) continue;
				const tint = this.color[i];
				const color = att.color ? tint.map((c, k) => c * att.color[k]) : tint;
				const blend = slot.blend ?? "normal";
				if (att.type === "region" || att.type === void 0) {
					const m = this.attachmentWorld(sk, i, att);
					const hw = att.width * .5;
					const hh = att.height * .5;
					out.push({
						kind: "region",
						image: this.imageOf(i, att),
						slot: i,
						attachment: att,
						positions: [
							[-hw, hh],
							[hw, hh],
							[hw, -hh],
							[-hw, -hh]
						].map((p) => m.apply(p)),
						uvs: [
							[0, 0],
							[1, 0],
							[1, 1],
							[0, 1]
						],
						color,
						blend
					});
				} else if (att.type === "mesh" || att.type === "linkedmesh") {
					const source = sk.meshSource(i, att);
					if (!source) continue;
					const flat = this.worldVertices(sk, i, att);
					const positions = [];
					for (let k = 0; k + 1 < flat.length; k += 2) positions.push([flat[k], flat[k + 1]]);
					out.push({
						kind: "mesh",
						slot: i,
						attachment: att,
						image: this.imageOf(i, att.type === "linkedmesh" ? att : source),
						positions,
						uvs: uvPairs(source),
						triangles: source.triangles,
						color,
						blend
					});
				}
			}
			return out;
		}
	};
	/** Deform deltas at `time`: each key's sparse values expanded, interpolated along its curve. */
	function sampleDeform(keys, time, n) {
		const expand = (k) => {
			const d = new Float64Array(n);
			const { offset = 0, vertices = [] } = k.value ?? {};
			for (let j = 0; j < vertices.length && offset + j < n; j++) d[offset + j] = vertices[j];
			return d;
		};
		const i = Math.max(0, keyIndexAt(keys, time));
		const a = keys[i];
		const b = keys[i + 1];
		const from = expand(a);
		if (!b || time <= a.time || a.curve === "stepped") return from;
		const to = expand(b);
		const e = ease(a.curve, (time - a.time) / (b.time - a.time), 0);
		for (let j = 0; j < n; j++) from[j] += (to[j] - from[j]) * e;
		return from;
	}
	/** Number of floats a deform key covers for `att` (one x/y pair per vertex or per bone weight). */
	function deformLength(att) {
		if (att.weights) return att.weights.reduce((n, v) => n + v.length * 2, 0);
		return (att.vertices?.length ?? vertexCount(att) * 2) | 0;
	}
	/** The local transform that gives world transform `world` under `parent` and inherit `mode`. */
	function localFromWorld(parent, world, mode) {
		if (!parent) return world.decompose();
		const [x, y] = parent.inverse().apply([world.tx, world.ty]);
		const keep = inheritWorld(parent, new Affine(), mode);
		keep.tx = 0;
		keep.ty = 0;
		const linear = keep.inverse().mul(new Affine(world.a, world.b, world.c, world.d, 0, 0));
		linear.tx = x;
		linear.ty = y;
		return linear.decompose();
	}
	const uvCache = /* @__PURE__ */ new WeakMap();
	/** A mesh's UVs as [u, v] pairs, cached per attachment (rebuilt if the UV array is replaced). */
	function uvPairs(source) {
		const hit = uvCache.get(source);
		if (hit && hit.uvs === source.uvs) return hit.pairs;
		const pairs = [];
		for (let k = 0; k + 1 < source.uvs.length; k += 2) pairs.push([source.uvs[k], source.uvs[k + 1]]);
		uvCache.set(source, {
			uvs: source.uvs,
			pairs
		});
		return pairs;
	}
	/**
	* Child world transform for the given inherit mode, written into `out` (which may be `local`).
	* Translation always goes through the full parent transform; the linear part through the part
	* of the parent that the mode keeps.
	*/
	function inheritWorld(parent, local, mode, out = new Affine()) {
		if (mode === "normal" || !mode) return Affine.multiply(parent, local, out);
		const tx = parent.a * local.tx + parent.c * local.ty + parent.tx;
		const ty = parent.b * local.tx + parent.d * local.ty + parent.ty;
		const sx = Math.hypot(parent.a, parent.b);
		const det = parent.determinant();
		let pa;
		let pb;
		let pc;
		let pd;
		switch (mode) {
			case "onlyTranslation":
				[pa, pb, pc, pd] = [
					1,
					0,
					0,
					1
				];
				break;
			case "noRotationOrReflection":
				[pa, pb, pc, pd] = [
					sx,
					0,
					0,
					sx > 1e-12 ? Math.abs(det) / sx : 0
				];
				break;
			case "noScale":
			case "noScaleOrReflection": {
				const ux = sx > 1e-12 ? parent.a / sx : 1;
				const uy = sx > 1e-12 ? parent.b / sx : 0;
				const flip = mode === "noScale" && det < 0 ? -1 : 1;
				[pa, pb, pc, pd] = [
					ux,
					uy,
					-uy * flip,
					ux * flip
				];
				break;
			}
			default: return Affine.multiply(parent, local, out);
		}
		return out.set(pa * local.a + pc * local.b, pb * local.a + pd * local.b, pa * local.c + pc * local.d, pb * local.c + pd * local.d, tx, ty);
	}
	/** Slot order for a draw order key: `offsets` move slots relative to their setup index. */
	function applyDrawOrder(count, offsets) {
		const identity = Array.from({ length: count }, (_, i) => i);
		if (!offsets || !offsets.length) return identity;
		const order = new Array(count).fill(-1);
		const unchanged = [];
		let original = 0;
		for (const { slot, offset } of [...offsets].sort((x, y) => x.slot - y.slot)) {
			if (slot >= count) continue;
			while (original < slot) unchanged.push(original++);
			const at = original + offset;
			if (at >= 0 && at < count && order[at] === -1) order[at] = original;
			else unchanged.push(original);
			original++;
		}
		while (original < count) unchanged.push(original++);
		for (let i = count - 1; i >= 0; i--) if (order[i] === -1) order[i] = unchanged.pop();
		return order;
	}
	//#endregion
	//#region src/core/scene.js
	/** Default distance from the camera to the picture plane, in world units (parallax strength). */
	const DEFAULT_FOCAL = 1e3;
	/** A clip with defaults for missing or invalid fields, or null when it has no animation. */
	function readClip(c) {
		if (!c || typeof c.animation !== "string" || !c.animation) return null;
		const num = (v, def, min = -Infinity) => typeof v === "number" && Number.isFinite(v) && v >= min ? v : def;
		return {
			animation: c.animation,
			start: num(c.start, 0, 0),
			in: num(c.in, 0, 0),
			out: c.out === null || c.out === void 0 ? null : num(c.out, null, 0),
			speed: num(c.speed, 1, .01),
			loops: Math.round(num(c.loops, 1, 0)),
			blend: num(c.blend, .2, 0)
		};
	}
	/** A scene with defaults (see the top of this file), or null for none. */
	function readScene(o) {
		if (!o || typeof o !== "object") return null;
		const actors = (Array.isArray(o.actors) ? o.actors : []).filter((a) => a && typeof a.id === "string" && typeof a.name === "string" && typeof a.bone === "string" && typeof a.slot === "string").map((a) => ({
			id: a.id,
			name: a.name,
			bone: a.bone,
			slot: a.slot,
			source: typeof a.source === "string" ? a.source : null,
			skin: typeof a.skin === "string" && a.skin ? a.skin : null,
			flip: !!a.flip,
			ground: typeof a.ground === "number" && Number.isFinite(a.ground) ? a.ground : 0,
			clips: Object.fromEntries(Object.entries(a.clips && typeof a.clips === "object" ? a.clips : {}).map(([shot, list]) => [shot, (Array.isArray(list) ? list : []).map(readClip).filter(Boolean).sort((x, y) => x.start - y.start)]))
		}));
		const depth = {};
		for (const [bone, z] of Object.entries(o.depth && typeof o.depth === "object" ? o.depth : {})) if (typeof z === "number" && Number.isFinite(z) && z > -950) depth[bone] = z;
		return {
			actors,
			depth,
			focal: typeof o.focal === "number" && o.focal > 0 ? o.focal : DEFAULT_FOCAL
		};
	}
	/** A new, empty scene. */
	function emptyScene() {
		return {
			actors: [],
			depth: {},
			focal: DEFAULT_FOCAL
		};
	}
	/** The part of the animation a clip plays: [in, out] in animation seconds. */
	function clipSpan(clip, anim) {
		const end = anim ? anim.duration : 0;
		const out = clip.out === null ? end : Math.min(clip.out, end || clip.out);
		return [Math.min(clip.in, out), out];
	}
	/** How long a clip lasts on the scene timeline (Infinity for loops = 0, which repeats until the next clip). */
	function clipLength(clip, anim) {
		const [a, b] = clipSpan(clip, anim);
		if (clip.loops === 0) return Infinity;
		return (b - a) * clip.loops / clip.speed;
	}
	/** The animation time a clip shows at scene time `t` (holding its last frame once it is over). */
	function clipTime(clip, anim, t) {
		const [a, b] = clipSpan(clip, anim);
		const span = b - a;
		const local = Math.max(0, t - clip.start) * clip.speed;
		if (span <= 0) return a;
		if (local >= (clip.loops === 0 ? Infinity : span * clip.loops)) return b;
		return a + local % span;
	}
	/**
	* What an actor shows at scene time `t` in `shot`: { clip, time } for the current clip and, while
	* crossfading from the clip before, `from: { clip, time }` and `alpha` (0 = all `from`, 1 = all
	* current). Null before the first clip (the actor stands in its setup pose).
	*/
	function actorStateAt(actor, actorDoc, shot, t) {
		const clips = actor.clips[shot] ?? [];
		let k = -1;
		for (let i = 0; i < clips.length; i++) if (clips[i].start <= t + 1e-9) k = i;
		if (k < 0) return null;
		const anim = (c) => actorDoc.animations.find((x) => x.name === c.animation);
		const cur = clips[k];
		const state = {
			clip: cur,
			anim: anim(cur),
			time: clipTime(cur, anim(cur), t),
			from: null,
			alpha: 1
		};
		if (k > 0 && cur.blend > 0 && t - cur.start < cur.blend) {
			const prev = clips[k - 1];
			state.from = {
				clip: prev,
				anim: anim(prev),
				time: clipTime(prev, anim(prev), t)
			};
			state.alpha = Math.max(0, Math.min(1, (t - cur.start) / cur.blend));
		}
		return state;
	}
	/** The scene time an actor's clips end in `shot` (finite clips only), for the shot's length. */
	function actorEnd(actor, actorDoc, shot) {
		let end = 0;
		for (const c of actor.clips[shot] ?? []) {
			const len = clipLength(c, actorDoc.animations.find((x) => x.name === c.animation));
			end = Math.max(end, c.start + (Number.isFinite(len) ? len : 0));
		}
		return end;
	}
	/**
	* The placement of an actor: its anchor bone's world transform, mirrored when flipped, with the
	* character raised or lowered by its ground offset so its feet stand on the anchor at any scale.
	*/
	function actorPlacement(stage, stagePose, actor) {
		const b = stage.bones.findIndex((x) => x.name === actor.bone);
		const w = b >= 0 ? stagePose.world[b].clone() : new Affine();
		if (actor.flip) {
			w.a = -w.a;
			w.b = -w.b;
		}
		const g = actor.ground ?? 0;
		if (g) {
			w.tx += w.c * g;
			w.ty += w.d * g;
		}
		return w;
	}
	/**
	* Poses an actor at scene time `t`: resets `pose`, applies its clip (crossfading from the previous
	* one), places it on its anchor bone and updates world transforms, simulating `physicsDelta`
	* seconds of physics. Returns the pose.
	*/
	function poseActor(stage, stagePose, actor, actorDoc, shot, t, pose, physicsDelta = 0) {
		if (actor.skin !== null && actorDoc.skins.some((s) => s.name === actor.skin)) actorDoc.skin = actor.skin;
		pose.reset(actorDoc);
		const st = actorStateAt(actor, actorDoc, shot, t);
		if (st?.from?.anim) pose.apply(actorDoc, st.from.anim, st.from.time, 1);
		if (st?.anim) pose.apply(actorDoc, st.anim, st.time, st.from?.anim ? st.alpha : 1);
		if (!pose.placement) pose.resetPhysics();
		pose.placement = actorPlacement(stage, stagePose, actor);
		pose.physicsDelta = physicsDelta;
		pose.updateWorld(actorDoc);
		return pose;
	}
	/** Depth factor of a layer at depth `z`: how much of the camera's motion it keeps up with. */
	function depthFactor(z, focal = DEFAULT_FOCAL) {
		return focal / (focal + z);
	}
	/** World position of the stage's `camera` bone in `pose`, or null when there is none. */
	function cameraPosition(stage, pose) {
		const c = stage.bones.findIndex((b) => b.name === "camera");
		return c >= 0 ? pose.world[c].apply([0, 0]) : null;
	}
	/**
	* Applies parallax to a posed stage: every bone with a depth moves, with its children, by
	* (1 - depthFactor) of how far the camera has moved from its setup position, so deep layers drift
	* behind near ones while keeping their drawn size. Does nothing without a camera bone or depths.
	*/
	function applyParallax(stage, scene, pose, setupCamera) {
		if (!scene || !Object.keys(scene.depth).length) return;
		const cam = cameraPosition(stage, pose);
		if (!cam || !setupCamera) return;
		const dx = cam[0] - setupCamera[0];
		const dy = cam[1] - setupCamera[1];
		if (Math.abs(dx) < 1e-9 && Math.abs(dy) < 1e-9) return;
		const desired = /* @__PURE__ */ new Map();
		for (const [name, z] of Object.entries(scene.depth)) {
			const b = stage.bones.findIndex((x) => x.name === name);
			if (b < 0 || !z) continue;
			const k = 1 - depthFactor(z, scene.focal);
			const w = pose.world[b].clone();
			w.tx += dx * k;
			w.ty += dy * k;
			desired.set(b, w);
		}
		if (desired.size) pose.setWorlds(stage, desired);
	}
	/** The camera bone's setup-pose world position, the reference for parallax. */
	function setupCameraPosition(stage) {
		return cameraPosition(stage, new Pose(stage));
	}
	/** Reads a scene manifest: { stage (file), skeletons (Map actor id -> file), scene }. */
	function readSceneManifest(o) {
		if (!o || typeof o !== "object" || typeof o.rigbyScene !== "number") throw new Error("not a Rigby2D scene manifest");
		if (o.rigbyScene > 1) throw new Error(`scene format ${o.rigbyScene} is newer than this runtime (1)`);
		if (typeof o.stage !== "string") throw new Error("the scene manifest names no stage skeleton");
		const skeletons = /* @__PURE__ */ new Map();
		for (const a of Array.isArray(o.actors) ? o.actors : []) if (a && typeof a.id === "string" && typeof a.skeleton === "string") skeletons.set(a.id, a.skeleton);
		return {
			stage: o.stage,
			skeletons,
			scene: readScene(o)
		};
	}
	/**
	* Loads an exported scene and returns a ScenePlayer. `loadSkeleton(file)` returns (or resolves to)
	* the Skeleton of a file named in the manifest, relative to it.
	*
	*   const player = await loadScene(manifest, async (f) => readSkeletonJson(await (await fetch(f)).json()).skeleton);
	*/
	async function loadScene(manifest, loadSkeleton) {
		const { stage: stageFile, skeletons, scene } = readSceneManifest(manifest);
		const stage = await loadSkeleton(stageFile);
		stage.scene = scene;
		const docs = /* @__PURE__ */ new Map();
		const byFile = /* @__PURE__ */ new Map();
		for (const [id, file] of skeletons) {
			if (!byFile.has(file)) byFile.set(file, await loadSkeleton(file));
			docs.set(id, byFile.get(file));
		}
		return new ScenePlayer(stage, docs);
	}
	/**
	* Plays a composed scene: the stage animation (`shot`), parallax and every actor's clips. For games
	* and players; the editor uses the same functions.
	*
	*   const player = new ScenePlayer(stage, actorDocs);   // actorDocs: Map actor id -> Skeleton
	*   player.play('intro');
	*   // every frame:
	*   player.update(dt);
	*   player.draw((sk, pose, actor) => renderer.drawSkeleton(sk, pose, lookupFor(actor)));
	*/
	var ScenePlayer = class {
		constructor(stage, actorDocs) {
			this.stage = stage;
			this.scene = stage.scene ?? emptyScene();
			this.actorDocs = actorDocs;
			this.pose = new Pose(stage);
			this.actorPoses = new Map(this.scene.actors.map((a) => [a.id, actorDocs.get(a.id) ? new Pose(actorDocs.get(a.id)) : null]));
			this.setupCamera = setupCameraPosition(stage);
			this.shot = stage.animations[0]?.name ?? null;
			this.time = 0;
			this.looping = false;
			this.pending = 0;
		}
		play(shot, looping = false) {
			this.shot = shot;
			this.time = 0;
			this.looping = looping;
			for (const p of this.actorPoses.values()) p?.resetPhysics();
			this.evaluate(0);
		}
		/** The shot's length: its stage animation, or the end of its last finite clip if later. */
		duration() {
			let end = this.stage.animations.find((a) => a.name === this.shot)?.duration ?? 0;
			for (const a of this.scene.actors) if (this.actorDocs.get(a.id)) end = Math.max(end, actorEnd(a, this.actorDocs.get(a.id), this.shot));
			return end;
		}
		update(dt) {
			let t = this.time + dt;
			const d = this.duration();
			if (d > 0 && t > d) t = this.looping ? t % d : d;
			this.time = t;
			this.evaluate(dt);
		}
		evaluate(dt) {
			const anim = this.stage.animations.find((a) => a.name === this.shot);
			this.pose.reset(this.stage);
			if (anim) this.pose.apply(this.stage, anim, Math.min(this.time, anim.duration), 1);
			this.pose.physicsDelta = dt;
			this.pose.updateWorld(this.stage);
			applyParallax(this.stage, this.scene, this.pose, this.setupCamera);
			for (const a of this.scene.actors) {
				const doc = this.actorDocs.get(a.id);
				const pose = this.actorPoses.get(a.id);
				if (doc && pose) poseActor(this.stage, this.pose, a, doc, this.shot, this.time, pose, dt);
			}
		}
		/**
		* Calls `drawStage(from, to)` for runs of stage slots and `drawActor(doc, pose, actor, tint)` at
		* each actor's slot, back to front. Simpler: `draw(fn)` with fn(sk, pose, actor) (see above).
		*/
		forEachLayer(drawActor) {
			for (const item of sceneDrawList(this.stage, this.scene, this.pose)) {
				if (!item.actor) continue;
				const doc = this.actorDocs.get(item.actor.id);
				const pose = this.actorPoses.get(item.actor.id);
				if (doc && pose) drawActor(doc, pose, item.actor, item.tint);
			}
		}
	};
	/**
	* The stage's draw order with actors in place: [{ slot, actor (or null), tint }] back to front.
	* An actor is drawn at its slot, tinted by the slot's color. Hidden when its slot's alpha is 0.
	*/
	function sceneDrawList(stage, scene, pose) {
		const bySlot = new Map((scene?.actors ?? []).map((a) => [a.slot, a]));
		const out = [];
		for (const i of pose.drawOrder) {
			const slot = stage.slots[i];
			if (!slot) continue;
			const actor = bySlot.get(slot.name) ?? null;
			out.push({
				slot: i,
				actor,
				tint: pose.color[i]
			});
		}
		return out;
	}
	/** Map slot index -> actor for a scene (for renderers that walk the stage's draw order). */
	function actorSlots(stage, scene) {
		const out = /* @__PURE__ */ new Map();
		for (const a of scene?.actors ?? []) {
			const i = stage.slots.findIndex((s) => s.name === a.slot);
			if (i >= 0) out.set(i, a);
		}
		return out;
	}
	//#endregion
	//#region src/core/model.js
	/** Version tag of the internal snapshot format. */
	const FORMAT = "rigby-snapshot/1";
	/** How a bone inherits its parent's transform. */
	const INHERIT_MODES = [
		"normal",
		"onlyTranslation",
		"noRotationOrReflection",
		"noScale",
		"noScaleOrReflection"
	];
	const BLEND_MODES = [
		"normal",
		"additive",
		"multiply",
		"screen"
	];
	/** How images are sampled when drawn scaled: 'linear' (smooth) or 'nearest' (sharp pixel art). */
	const TEXTURE_FILTERS = ["linear", "nearest"];
	const ATTACHMENT_TYPES = [
		"region",
		"mesh",
		"linkedmesh",
		"boundingbox",
		"path",
		"point",
		"clipping"
	];
	/**
	* Output settings used when rendering animations: frame rate, frame size in pixels, background
	* (null = transparent, else [r, g, b, a] in 0..1) and the framed area: null fits the animation
	* automatically, else { x, y, scale } is the world point at the frame's center and the world units
	* per output pixel.
	*/
	function defaultSettings() {
		return {
			fps: 30,
			width: 1920,
			height: 1080,
			background: null,
			frame: null
		};
	}
	var LoadError = class extends Error {
		constructor(kind, message) {
			super(kind === "json" ? `invalid JSON: ${message}` : `invalid skeleton: ${message}`);
			this.name = "LoadError";
			this.kind = kind;
		}
	};
	function makeBone(name, parent, setup, length) {
		return {
			name,
			parent,
			length,
			setup,
			inherit: "normal",
			skinRequired: false,
			color: null
		};
	}
	/** A draw-order entry attached to a bone, holding the default skin's attachments. */
	function makeSlot(name, bone, attachment) {
		return {
			name,
			bone,
			attachments: attachment ? [attachment] : [],
			attachment: attachment ? attachment.name : null,
			color: [
				1,
				1,
				1,
				1
			],
			dark: null,
			blend: "normal"
		};
	}
	/** A textured quad positioned relative to its slot's bone. */
	function makeAttachment(name, image, offset, width, height) {
		return {
			name,
			type: "region",
			image,
			offset,
			width,
			height,
			color: [
				1,
				1,
				1,
				1
			]
		};
	}
	/** Finds an attachment of the default skin by name. */
	function findAttachment(slot, name) {
		return slot.attachments.find((a) => a.name === name);
	}
	/**
	* Re-expresses an attachment in another bone's space, keeping it where it is (`toNew`: an Affine
	* from the old bone's space to the new one's). Regions and points have an offset; meshes, bounding
	* boxes, paths and clipping shapes have vertices in the bone's space unless they are weighted
	* (weighted vertices belong to their bones, not the slot's). Linked meshes use their parent's.
	*/
	function moveAttachment(att, toNew) {
		if (att.offset) att.offset = toNew.mul(toAffine(att.offset)).decompose();
		else if (Array.isArray(att.vertices) && !att.weights) for (let i = 0; i + 1 < att.vertices.length; i += 2) [att.vertices[i], att.vertices[i + 1]] = toNew.apply([att.vertices[i], att.vertices[i + 1]]);
	}
	/** Number of vertices of a mesh-like attachment. */
	function vertexCount(att) {
		if (att.weights) return att.weights.length;
		if (att.type === "mesh") return att.uvs.length / 2;
		return att.vertexCount ?? (att.vertices?.length ?? 0) / 2;
	}
	/** A complete rig: bones, slots with their attachments, skins, constraints, events and animations. */
	var Skeleton = class Skeleton {
		constructor() {
			this.format = FORMAT;
			this.name = "untitled";
			/** Bones ordered so that every parent comes before its children. Bone 0 is the root. */
			this.bones = [makeBone("root", null, identityTransform(), 0)];
			/** Slots in draw order (first is drawn at the back). Their `attachments` are the default skin. */
			this.slots = [];
			/** Additional skins: { name, slots: [{ slot, attachments }], bones, ik, color, extra }. */
			this.skins = [];
			/** Active skin name (null = default skin only). */
			this.skin = null;
			/** IK constraints: { name, order, skinRequired, bones, target, mix, softness, bendPositive, compress, stretch, uniform }. */
			this.ik = [];
			/** Event definitions: { name, int, float, string, audio, volume, balance }. */
			this.events = [];
			/** @type {Animation[]} */
			this.animations = [];
			/** Source images used by attachments (editor projects): { name, path, width, height }. */
			this.images = [];
			/** Skeleton header (hash, version, bounds, fps, folders) when imported from skeleton JSON. */
			this.header = null;
			/** Data Rigby2D keeps for round trips: constraints in their file form and unknown fields. */
			this.extra = {};
			/** Output settings (see `defaultSettings`). */
			this.settings = defaultSettings();
			/** Whether the file this came from stored settings (then saving keeps them, even at defaults). */
			this.settingsInFile = false;
			/** Texture filtering for the viewport, renders and the exported atlas (see TEXTURE_FILTERS). */
			this.textureFilter = "linear";
			/** Pose library: { name, bones: { bone name: local transform }, slots: { slot name: attachment } }. */
			this.poses = [];
			/** Facial controllers: { name, from (pose name or null = setup pose), to (pose name), value }. */
			this.controllers = [];
			/** Editor workspace the project is set up for ('game' or 'film'); null = the user's default. */
			this.workspace = null;
			/** Audio tracks: { sound (file in the work file), animation (name), offset (s), volume }. */
			this.audio = [];
			/**
			* Scene composition (see scene.js): actors placed on this skeleton as a stage, layer depths and
			* focal length; null for an ordinary character project. Actor characters are stored next to
			* the project in the work file (actors/<id>/), not here.
			*/
			this.scene = null;
		}
		static fromJson(json) {
			let obj;
			try {
				obj = JSON.parse(json);
			} catch (e) {
				throw new LoadError("json", e.message);
			}
			const sk = Skeleton.fromObject(obj);
			const err = sk.validate();
			if (err) throw new LoadError("invalid", err);
			return sk;
		}
		/** Builds a skeleton from parsed JSON, filling defaults. Throws LoadError on bad types. */
		static fromObject(o) {
			try {
				return readSkeleton(o);
			} catch (e) {
				if (e instanceof LoadError) throw e;
				throw new LoadError("json", e.message);
			}
		}
		toObject() {
			return writeSkeleton(this);
		}
		/** Compact JSON of the whole document (used for undo history and change tracking). */
		toSnapshot() {
			return JSON.stringify(this.toObject());
		}
		toJson() {
			return JSON.stringify(this.toObject(), null, 2);
		}
		clone() {
			return Skeleton.fromObject(this.toObject());
		}
		/** Checks structural invariants (parent ordering and index ranges). Returns an error or null. */
		validate() {
			const nb = this.bones.length;
			const ns = this.slots.length;
			if (nb === 0) return "skeleton has no bones";
			for (let i = 0; i < nb; i++) {
				const p = this.bones[i].parent;
				if (p !== null && p >= i) return `bone '${this.bones[i].name}' must come after its parent`;
			}
			const checkWeights = (att, where) => {
				for (const v of att.weights ?? []) for (const w of v) if (w.bone >= nb) return `${where} references missing bone ${w.bone}`;
				return null;
			};
			for (const s of this.slots) {
				if (s.bone >= nb) return `slot '${s.name}' references missing bone ${s.bone}`;
				for (const a of s.attachments) {
					const e = checkWeights(a, `attachment '${a.name}'`);
					if (e) return e;
				}
			}
			for (const skin of this.skins) for (const e of skin.slots) {
				if (e.slot >= ns) return `skin '${skin.name}' references missing slot ${e.slot}`;
				for (const a of e.attachments) {
					const err = checkWeights(a, `attachment '${a.name}'`);
					if (err) return err;
				}
			}
			for (const c of this.ik) if (c.target >= nb || c.bones.some((b) => b >= nb)) return `IK constraint '${c.name}' references a missing bone`;
			for (const a of this.animations) {
				for (const t of a.bones) if (t.bone >= nb) return `animation '${a.name}' references missing bone ${t.bone}`;
				for (const t of a.slots) if (t.slot >= ns) return `animation '${a.name}' references missing slot ${t.slot}`;
				for (const t of a.deform) if (t.slot >= ns) return `animation '${a.name}' references missing slot ${t.slot}`;
				for (const t of a.ik) if (t.constraint >= this.ik.length) return `animation '${a.name}' references missing IK constraint`;
			}
			return null;
		}
		boneIndex(name) {
			const i = this.bones.findIndex((b) => b.name === name);
			return i < 0 ? null : i;
		}
		slotIndex(name) {
			const i = this.slots.findIndex((s) => s.name === name);
			return i < 0 ? null : i;
		}
		animation(name) {
			return this.animations.find((a) => a.name === name);
		}
		findSkin(name) {
			return this.skins.find((s) => s.name === name);
		}
		/** Attachments a skin defines for a slot (the default skin when `skinName` is null). */
		skinAttachments(slot, skinName) {
			if (skinName === null || skinName === void 0 || skinName === "default") return this.slots[slot]?.attachments ?? [];
			return this.findSkin(skinName)?.slots.find((e) => e.slot === slot)?.attachments ?? [];
		}
		/** Resolves an attachment by slot and name: active skin first, then the default skin. */
		attachment(slot, name, skinName = this.skin) {
			if (name === null || name === void 0) return void 0;
			if (skinName) {
				const found = this.skinAttachments(slot, skinName).find((a) => a.name === name);
				if (found) return found;
			}
			return this.slots[slot]?.attachments.find((a) => a.name === name);
		}
		/** The mesh that holds geometry for `att` (itself, or the parent of a linked mesh). */
		meshSource(slot, att) {
			if (att.type !== "linkedmesh") return att;
			const parent = this.skinAttachments(slot, att.skin).find((a) => a.name === att.parent) ?? this.attachment(slot, att.parent);
			return parent && parent.type === "mesh" ? parent : null;
		}
		children(bone) {
			const out = [];
			this.bones.forEach((b, i) => {
				if (b.parent === bone) out.push(i);
			});
			return out;
		}
		/** Returns true if `bone` is `ancestor` or one of its descendants. */
		isDescendant(bone, ancestor) {
			let cur = bone;
			while (cur !== null && cur !== void 0) {
				if (cur === ancestor) return true;
				cur = this.bones[cur].parent;
			}
			return false;
		}
		/** Returns a name based on `base` that no bone uses yet. */
		uniqueBoneName(base) {
			return uniqueName(base, (n) => this.boneIndex(n) !== null);
		}
		uniqueSlotName(base) {
			return uniqueName(base, (n) => this.slotIndex(n) !== null);
		}
		/**
		* Adds a bone, inserting it right after its parent's subtree so ordering stays valid.
		* Returns the new bone's index.
		*/
		addBone(bone) {
			bone.inherit ??= "normal";
			bone.skinRequired ??= false;
			bone.color ??= null;
			let index;
			if (bone.parent === null) index = this.bones.length;
			else {
				const p = bone.parent;
				index = p + 1;
				while (index < this.bones.length && this.isDescendant(index, p)) index++;
			}
			this.bones.splice(index, 0, bone);
			const remap = (i) => i >= index ? i + 1 : i;
			this.bones.forEach((b, i) => {
				if (i !== index && b.parent !== null) b.parent = remap(b.parent);
			});
			this.remapBoneRefs(remap);
			return index;
		}
		/** Removes a bone and its descendants, together with their slots, constraints and timelines. */
		removeBone(bone) {
			if (bone === 0) return;
			const removed = this.bones.map((_, i) => this.isDescendant(i, bone));
			const newIndex = [];
			let next = 0;
			for (const r of removed) newIndex.push(r ? null : next++);
			this.bones = this.bones.filter((_, i) => !removed[i]);
			for (const b of this.bones) b.parent = b.parent === null ? null : newIndex[b.parent];
			for (let s = this.slots.length - 1; s >= 0; s--) if (removed[this.slots[s].bone]) this.removeSlot(s);
			this.remapBoneRefs((i) => newIndex[i]);
			pruneConstraints(this);
		}
		/** Moves a bone (and its subtree) under a new parent, preserving bone ordering. */
		reparentBone(bone, newParent) {
			if (bone === 0 || this.isDescendant(newParent, bone)) return;
			const all = this.bones.map((_, i) => i);
			const subtree = all.filter((i) => this.isDescendant(i, bone));
			const order = all.filter((i) => !subtree.includes(i));
			let insertAt = order.indexOf(newParent) + 1;
			while (insertAt < order.length && this.isDescendant(order[insertAt], newParent)) insertAt++;
			const newOrder = [
				...order.slice(0, insertAt),
				...subtree,
				...order.slice(insertAt)
			];
			const newIndex = [];
			newOrder.forEach((old, n) => newIndex[old] = n);
			this.bones[bone].parent = newParent;
			this.bones = newOrder.map((o) => this.bones[o]);
			for (const b of this.bones) if (b.parent !== null) b.parent = newIndex[b.parent];
			this.remapBoneRefs((i) => newIndex[i]);
		}
		removeSlot(slot) {
			this.slots.splice(slot, 1);
			this.remapSlotRefs((i) => i === slot ? null : i > slot ? i - 1 : i);
			pruneConstraints(this);
		}
		/** Moves a slot in draw order from `from` to `to`. */
		moveSlot(from, to) {
			if (from === to || from >= this.slots.length || to >= this.slots.length) return;
			const [s] = this.slots.splice(from, 1);
			this.slots.splice(to, 0, s);
			this.remapSlotRefs((i) => {
				if (i === from) return to;
				if (from < to && i > from && i <= to) return i - 1;
				if (to < from && i >= to && i < from) return i + 1;
				return i;
			});
		}
		/** `map` returns the new index of a slot, or null if it was removed. */
		remapSlotRefs(map) {
			const keep = (i) => map(i) !== null && map(i) !== void 0;
			for (const skin of this.skins) {
				skin.slots = skin.slots.filter((e) => keep(e.slot));
				for (const e of skin.slots) e.slot = map(e.slot);
			}
			for (const a of this.animations) {
				a.slots = a.slots.filter((t) => keep(t.slot));
				for (const t of a.slots) t.slot = map(t.slot);
				a.deform = a.deform.filter((t) => keep(t.slot));
				for (const t of a.deform) t.slot = map(t.slot);
				for (const k of a.drawOrder) {
					if (!k.value) continue;
					k.value = k.value.filter((o) => keep(o.slot));
					for (const o of k.value) o.slot = map(o.slot);
				}
			}
			const clipEnd = (att) => {
				if (att.type === "clipping" && att.end !== null && att.end !== void 0) att.end = keep(att.end) ? map(att.end) : null;
			};
			for (const s of this.slots) s.attachments.forEach(clipEnd);
			for (const skin of this.skins) for (const e of skin.slots) e.attachments.forEach(clipEnd);
		}
		/** `map` returns the new index of a bone, or null if it was removed. */
		remapBoneRefs(map) {
			const keep = (i) => map(i) !== null && map(i) !== void 0;
			const remapWeights = (att) => {
				for (const v of att.weights ?? []) for (const w of v) w.bone = map(w.bone) ?? 0;
			};
			for (const s of this.slots) {
				s.bone = map(s.bone) ?? 0;
				s.attachments.forEach(remapWeights);
			}
			for (const skin of this.skins) {
				skin.bones = skin.bones.filter(keep).map(map);
				for (const e of skin.slots) e.attachments.forEach(remapWeights);
			}
			const removedIk = [];
			this.ik = this.ik.filter((c, i) => {
				const ok = keep(c.target) && c.bones.every(keep);
				if (!ok) removedIk.push(i);
				return ok;
			});
			for (const c of this.ik) {
				c.target = map(c.target);
				c.bones = c.bones.map(map);
			}
			for (const a of this.animations) {
				a.bones = a.bones.filter((t) => keep(t.bone));
				for (const t of a.bones) t.bone = map(t.bone);
				if (removedIk.length) {
					a.ik = a.ik.filter((t) => !removedIk.includes(t.constraint));
					for (const t of a.ik) t.constraint -= removedIk.filter((r) => r < t.constraint).length;
				}
			}
		}
	};
	function uniqueName(base, taken) {
		if (!taken(base)) return base;
		for (let n = 2;; n++) {
			const name = `${base}${n}`;
			if (!taken(name)) return name;
		}
	}
	function num(v, def, what) {
		if (v === void 0 || v === null) {
			if (def === void 0) throw new LoadError("json", `missing field \`${what}\``);
			return def;
		}
		if (typeof v !== "number" || !Number.isFinite(v)) throw new LoadError("json", `\`${what}\` must be a number`);
		return v;
	}
	function index(v, what, optional = false) {
		if ((v === void 0 || v === null) && optional) return null;
		if (!Number.isInteger(v) || v < 0) throw new LoadError("json", `\`${what}\` must be a non-negative integer`);
		return v;
	}
	function str(v, def, what) {
		if (v === void 0 || v === null) {
			if (def === void 0) throw new LoadError("json", `missing field \`${what}\``);
			return def;
		}
		if (typeof v !== "string") throw new LoadError("json", `\`${what}\` must be a string`);
		return v;
	}
	function arr(v, what) {
		if (v === void 0 || v === null) return [];
		if (!Array.isArray(v)) throw new LoadError("json", `\`${what}\` must be an array`);
		return v;
	}
	function vec(v, n, what) {
		if (!Array.isArray(v) || n !== null && v.length !== n) throw new LoadError("json", `\`${what}\` must have ${n} numbers`);
		return v.map((x) => num(x, void 0, what));
	}
	const optVec = (v, n, what) => v === void 0 || v === null ? null : vec(v, n, what);
	const bool = (v, def) => typeof v === "boolean" ? v : def;
	const oneOf = (v, list, def) => list.includes(v) ? v : def;
	const raw = (v) => v === void 0 ? void 0 : JSON.parse(JSON.stringify(v));
	/** Unknown data kept for round trips (e.g. nonessential fields from imported files) lives in `extra`. */
	const extraOf = (o) => o.extra && typeof o.extra === "object" && Object.keys(o.extra).length ? { extra: raw(o.extra) } : {};
	const writeExtra = (out, o) => {
		if (o.extra && Object.keys(o.extra).length) out.extra = raw(o.extra);
	};
	function readTransform$1(o) {
		return {
			x: num(o.x, 0, "x"),
			y: num(o.y, 0, "y"),
			rotation: num(o.rotation, 0, "rotation"),
			scale_x: num(o.scale_x, 1, "scale_x"),
			scale_y: num(o.scale_y, 1, "scale_y"),
			shear_x: num(o.shear_x, 0, "shear_x"),
			shear_y: num(o.shear_y, 0, "shear_y")
		};
	}
	function writeTransform(t) {
		const o = {
			x: t.x,
			y: t.y,
			rotation: t.rotation,
			scale_x: t.scale_x,
			scale_y: t.scale_y
		};
		if (t.shear_x) o.shear_x = t.shear_x;
		if (t.shear_y) o.shear_y = t.shear_y;
		return o;
	}
	function readKeys(list, what, readValue) {
		return arr(list, what).map((k) => makeKey(num(k.time, void 0, "time"), readValue(k.value), cloneCurve(k.curve ?? "linear")));
	}
	function writeKeys(keys, writeValue) {
		return keys.map((k) => {
			const out = {
				time: k.time,
				value: writeValue(k.value)
			};
			if (k.curve !== "linear") out.curve = cloneCurve(k.curve);
			return out;
		});
	}
	const optName = (v) => v === null || v === void 0 ? null : str(v, void 0, "value");
	const copy = (v) => Array.isArray(v) ? v.slice() : v && typeof v === "object" ? raw(v) : v;
	const BONE_VALUE = {
		rotate: (v) => num(v, void 0, "value"),
		translate: (v) => vec(v, 2, "value"),
		scale: (v) => vec(v, 2, "value"),
		shear: (v) => vec(v, 2, "value"),
		translateX: (v) => num(v, void 0, "value"),
		translateY: (v) => num(v, void 0, "value"),
		scaleX: (v) => num(v, void 0, "value"),
		scaleY: (v) => num(v, void 0, "value"),
		shearX: (v) => num(v, void 0, "value"),
		shearY: (v) => num(v, void 0, "value"),
		inherit: (v) => oneOf(v, INHERIT_MODES, "normal")
	};
	const SLOT_VALUE = {
		attachment: optName,
		color: (v) => vec(v, 4, "value"),
		rgb: (v) => vec(v, 3, "value"),
		alpha: (v) => num(v, void 0, "value"),
		rgba2: (v) => vec(v, 7, "value"),
		rgb2: (v) => vec(v, 6, "value")
	};
	function readAttachment$2(a) {
		const type = oneOf(a.type, ATTACHMENT_TYPES, "region");
		const out = {
			name: str(a.name, void 0, "name"),
			type,
			image: str(a.image, a.name, "image"),
			color: a.color === void 0 ? [
				1,
				1,
				1,
				1
			] : vec(a.color, 4, "color")
		};
		if (type === "region" || type === "point") out.offset = readTransform$1(a);
		if (type === "region" || a.width !== void 0) out.width = num(a.width, void 0, "width");
		if (type === "region" || a.height !== void 0) out.height = num(a.height, void 0, "height");
		if (type === "mesh") {
			out.uvs = vec(a.uvs, null, "uvs");
			out.triangles = arr(a.triangles, "triangles").map((i) => index(i, "triangles"));
			out.hull = num(a.hull, 0, "hull");
			out.edges = a.edges ? arr(a.edges, "edges").map((i) => index(i, "edges")) : null;
		}
		if (type === "linkedmesh") {
			out.parent = str(a.parent, void 0, "parent");
			out.skin = a.skin === void 0 || a.skin === null ? null : str(a.skin, void 0, "skin");
			out.deform = bool(a.deform, true);
		}
		if ([
			"mesh",
			"boundingbox",
			"path",
			"clipping"
		].includes(type)) {
			out.vertices = a.vertices ? vec(a.vertices, null, "vertices") : null;
			out.weights = a.weights ? arr(a.weights, "weights").map((v) => arr(v, "weights").map((w) => ({
				bone: index(w.bone, "bone"),
				x: num(w.x, 0, "x"),
				y: num(w.y, 0, "y"),
				weight: num(w.weight, 0, "weight")
			}))) : null;
			if (type !== "mesh") out.vertexCount = index(a.vertexCount ?? 0, "vertexCount");
		}
		if (type === "path") {
			out.closed = bool(a.closed, false);
			out.constantSpeed = bool(a.constantSpeed, true);
			out.lengths = a.lengths ? vec(a.lengths, null, "lengths") : [];
		}
		if (type === "clipping") out.end = index(a.end, "end", true);
		if (a.sequence !== void 0) out.sequence = raw(a.sequence);
		if (a.colorSet) out.colorSet = true;
		Object.assign(out, extraOf(a));
		return out;
	}
	function writeAttachment$1(a) {
		const o = { name: a.name };
		if (a.type !== "region") o.type = a.type;
		if (a.image !== a.name) o.image = a.image;
		if (a.offset) Object.assign(o, writeTransform(a.offset));
		if (a.width !== void 0) o.width = a.width;
		if (a.height !== void 0) o.height = a.height;
		if (a.color && a.color.some((c) => c !== 1)) o.color = a.color.slice();
		for (const k of [
			"uvs",
			"triangles",
			"hull",
			"edges",
			"vertices",
			"vertexCount",
			"parent",
			"skin",
			"deform",
			"closed",
			"constantSpeed",
			"lengths",
			"end"
		]) if (a[k] !== void 0 && a[k] !== null) o[k] = copy(a[k]);
		if (a.weights) o.weights = a.weights.map((v) => v.map((w) => ({ ...w })));
		if (a.sequence !== void 0) o.sequence = raw(a.sequence);
		if (a.colorSet) o.colorSet = true;
		writeExtra(o, a);
		return o;
	}
	function readSkeleton(o) {
		if (o === null || typeof o !== "object") throw new LoadError("json", "expected an object");
		const sk = new Skeleton();
		sk.format = str(o.format, FORMAT, "format");
		sk.name = str(o.name, "", "name");
		if (!Array.isArray(o.bones)) throw new LoadError("json", "missing field `bones`");
		sk.bones = o.bones.map((b) => ({
			...makeBone(str(b.name, void 0, "name"), index(b.parent, "parent", true), readTransform$1(b), num(b.length, 0, "length")),
			inherit: oneOf(b.inherit, INHERIT_MODES, "normal"),
			skinRequired: bool(b.skinRequired, false),
			color: b.color === void 0 || b.color === null ? null : str(b.color, void 0, "color"),
			...extraOf(b)
		}));
		sk.slots = arr(o.slots, "slots").map((s) => ({
			name: str(s.name, void 0, "name"),
			bone: index(s.bone, "bone"),
			attachments: arr(s.attachments, "attachments").map(readAttachment$2),
			attachment: s.attachment === void 0 || s.attachment === null ? null : str(s.attachment, void 0, "attachment"),
			color: s.color === void 0 ? [
				1,
				1,
				1,
				1
			] : vec(s.color, 4, "color"),
			dark: optVec(s.dark, 3, "dark"),
			blend: oneOf(s.blend, BLEND_MODES, "normal"),
			...extraOf(s)
		}));
		sk.skins = arr(o.skins, "skins").map((skin) => ({
			name: str(skin.name, void 0, "name"),
			slots: arr(skin.slots, "slots").map((e) => ({
				slot: index(e.slot, "slot"),
				attachments: arr(e.attachments, "attachments").map(readAttachment$2)
			})),
			bones: arr(skin.bones, "bones").map((b) => index(b, "bones")),
			ik: arr(skin.ik, "ik").map((i) => index(i, "ik")),
			color: skin.color ?? null,
			extra: raw(skin.extra) ?? {}
		}));
		sk.skin = o.skin === void 0 || o.skin === null ? null : str(o.skin, void 0, "skin");
		sk.ik = arr(o.ik, "ik").map((c) => ({
			name: str(c.name, void 0, "name"),
			order: num(c.order, 0, "order"),
			skinRequired: bool(c.skinRequired, false),
			bones: arr(c.bones, "bones").map((b) => index(b, "bones")),
			target: index(c.target, "target"),
			mix: num(c.mix, 1, "mix"),
			softness: num(c.softness, 0, "softness"),
			bendPositive: bool(c.bendPositive, true),
			compress: bool(c.compress, false),
			stretch: bool(c.stretch, false),
			uniform: bool(c.uniform, false),
			...extraOf(c)
		}));
		sk.events = arr(o.events, "events").map((e) => ({
			name: str(e.name, void 0, "name"),
			int: num(e.int, 0, "int"),
			float: num(e.float, 0, "float"),
			string: e.string === void 0 || e.string === null ? null : str(e.string, void 0, "string"),
			audio: e.audio === void 0 || e.audio === null ? null : str(e.audio, void 0, "audio"),
			volume: num(e.volume, 1, "volume"),
			balance: num(e.balance, 0, "balance"),
			...extraOf(e)
		}));
		sk.animations = arr(o.animations, "animations").map((a) => {
			const anim = new Animation(str(a.name, void 0, "name"), num(a.duration, void 0, "duration"));
			anim.bones = arr(a.bones, "bones").map((t) => {
				const tl = emptyBoneTimeline(index(t.bone, "bone"));
				for (const ch of BONE_CHANNELS) tl[ch] = readKeys(t[ch], ch, BONE_VALUE[ch]);
				return tl;
			});
			anim.slots = arr(a.slots, "slots").map((t) => {
				const tl = emptySlotTimeline(index(t.slot, "slot"));
				for (const ch of SLOT_CHANNELS) tl[ch] = readKeys(t[ch], ch, SLOT_VALUE[ch]);
				return tl;
			});
			anim.deform = arr(a.deform, "deform").map((t) => ({
				skin: t.skin ?? null,
				slot: index(t.slot, "slot"),
				attachment: str(t.attachment, void 0, "attachment"),
				keys: readKeys(t.keys, "keys", (v) => ({
					offset: index(v?.offset ?? 0, "offset"),
					vertices: vec(v?.vertices ?? [], null, "vertices")
				}))
			}));
			anim.drawOrder = readKeys(a.drawOrder, "drawOrder", (v) => v === null || v === void 0 ? null : arr(v, "value").map((e) => ({
				slot: index(e.slot, "slot"),
				offset: num(e.offset, 0, "offset")
			})));
			anim.events = arr(a.events, "events").map((e) => ({
				...raw(e),
				time: num(e.time, 0, "time"),
				name: str(e.name, void 0, "name")
			}));
			anim.ik = arr(a.ik, "ik").map((t) => ({
				constraint: index(t.constraint, "constraint"),
				keys: readKeys(t.keys, "keys", (v) => ({ ...raw(v) }))
			}));
			anim.extra = raw(a.extra) ?? {};
			return anim;
		});
		sk.images = arr(o.images, "images").map((i) => ({
			name: str(i.name, void 0, "name"),
			path: i.path === void 0 || i.path === null ? null : str(i.path, void 0, "path"),
			width: index(i.width, "width"),
			height: index(i.height, "height")
		}));
		sk.header = raw(o.header) ?? null;
		sk.extra = raw(o.extra) ?? {};
		sk.settings = readSettings(o.settings);
		sk.settingsInFile = o.settings !== void 0;
		sk.textureFilter = oneOf(o.textureFilter, TEXTURE_FILTERS, "linear");
		sk.poses = readPoses(o.poses);
		sk.controllers = readControllers(o.controllers);
		sk.workspace = oneOf(o.workspace, ["game", "film"], null);
		sk.scene = readScene(o.scene);
		sk.audio = arr(o.audio, "audio").filter((t) => t && typeof t.sound === "string" && typeof t.animation === "string").map((t) => ({
			sound: t.sound,
			animation: t.animation,
			offset: Number.isFinite(t.offset) ? t.offset : 0,
			volume: Number.isFinite(t.volume) ? Math.max(0, t.volume) : 1
		}));
		return sk;
	}
	/** Output settings with defaults for missing or invalid values. */
	function readSettings(o) {
		const d = defaultSettings();
		if (!o || typeof o !== "object") return d;
		const positive = (v, def, max) => typeof v === "number" && Number.isFinite(v) && v > 0 && v <= max ? v : def;
		const color = (c) => Array.isArray(c) && c.length === 4 && c.every((v) => typeof v === "number" && v >= 0 && v <= 1) ? c.slice() : null;
		const f = o.frame;
		const frame = f && typeof f === "object" && [f.x, f.y].every((v) => typeof v === "number" && Number.isFinite(v)) && positive(f.scale, 0, 1e6) > 0 ? {
			x: f.x,
			y: f.y,
			scale: f.scale,
			...f.camera ? { camera: true } : {}
		} : null;
		return {
			fps: positive(o.fps, d.fps, 240),
			width: Math.round(positive(o.width, d.width, 16384)),
			height: Math.round(positive(o.height, d.height, 16384)),
			background: color(o.background),
			frame
		};
	}
	function writeSkeleton(sk) {
		const out = {
			format: sk.format,
			name: sk.name,
			bones: sk.bones.map((b) => {
				const o = { name: b.name };
				if (b.parent !== null) o.parent = b.parent;
				o.length = b.length;
				Object.assign(o, writeTransform(b.setup));
				if (b.inherit && b.inherit !== "normal") o.inherit = b.inherit;
				if (b.skinRequired) o.skinRequired = true;
				if (b.color) o.color = b.color;
				writeExtra(o, b);
				return o;
			}),
			slots: sk.slots.map((s) => {
				const o = {
					name: s.name,
					bone: s.bone,
					attachments: s.attachments.map(writeAttachment$1)
				};
				if (s.attachment !== null) o.attachment = s.attachment;
				o.color = s.color.slice();
				if (s.dark) o.dark = s.dark.slice();
				if (s.blend && s.blend !== "normal") o.blend = s.blend;
				writeExtra(o, s);
				return o;
			})
		};
		if (sk.skins.length) out.skins = sk.skins.map((skin) => {
			const o = {
				name: skin.name,
				slots: skin.slots.map((e) => ({
					slot: e.slot,
					attachments: e.attachments.map(writeAttachment$1)
				}))
			};
			if (skin.bones.length) o.bones = skin.bones.slice();
			if (skin.ik.length) o.ik = skin.ik.slice();
			if (skin.color) o.color = skin.color;
			if (Object.keys(skin.extra ?? {}).length) o.extra = raw(skin.extra);
			return o;
		});
		if (sk.skin) out.skin = sk.skin;
		if (sk.ik.length) out.ik = sk.ik.map((c) => ({
			...c,
			bones: c.bones.slice()
		}));
		if (sk.events.length) out.events = sk.events.map((e) => ({ ...e }));
		out.animations = sk.animations.map((a) => {
			const o = {
				name: a.name,
				duration: a.duration
			};
			if (a.bones.length) o.bones = a.bones.map((t) => {
				const tl = { bone: t.bone };
				for (const ch of BONE_CHANNELS) if (t[ch].length) tl[ch] = writeKeys(t[ch], copy);
				return tl;
			});
			if (a.slots.length) o.slots = a.slots.map((t) => {
				const tl = { slot: t.slot };
				for (const ch of SLOT_CHANNELS) if (t[ch].length) tl[ch] = writeKeys(t[ch], copy);
				return tl;
			});
			if (a.deform.length) o.deform = a.deform.map((t) => ({
				skin: t.skin,
				slot: t.slot,
				attachment: t.attachment,
				keys: writeKeys(t.keys, (v) => ({
					offset: v.offset,
					vertices: v.vertices.slice()
				}))
			}));
			if (a.drawOrder.length) o.drawOrder = writeKeys(a.drawOrder, (v) => v ? v.map((e) => ({ ...e })) : null);
			if (a.events.length) o.events = a.events.map((e) => ({ ...e }));
			if (a.ik.length) o.ik = a.ik.map((t) => ({
				constraint: t.constraint,
				keys: writeKeys(t.keys, (v) => ({ ...v }))
			}));
			if (Object.keys(a.extra).length) o.extra = raw(a.extra);
			return o;
		});
		if (sk.images.length) out.images = sk.images.map((i) => {
			const o = { name: i.name };
			if (i.path !== null) o.path = i.path;
			o.width = i.width;
			o.height = i.height;
			return o;
		});
		if (sk.header) out.header = raw(sk.header);
		if (Object.keys(sk.extra).length) out.extra = raw(sk.extra);
		if (sk.settingsInFile || JSON.stringify(sk.settings) !== JSON.stringify(defaultSettings())) out.settings = raw(sk.settings);
		if (sk.textureFilter !== "linear") out.textureFilter = sk.textureFilter;
		if (sk.poses.length) out.poses = raw(sk.poses);
		if (sk.controllers.length) out.controllers = raw(sk.controllers);
		if (sk.workspace) out.workspace = sk.workspace;
		if (sk.audio.length) out.audio = raw(sk.audio);
		if (sk.scene) out.scene = raw(sk.scene);
		return out;
	}
	//#endregion
	//#region src/core/state.js
	/**
	* A playing animation on a track. `alpha` scales the track's influence (layers), `timeScale`
	* its speed. `delay` (queued entries) is seconds after the previous entry started, or null to
	* start when the previous one ends.
	*/
	var TrackEntry = class {
		constructor(track, animation, name, looping, mix, delay) {
			this.track = track;
			this.animation = animation;
			this.name = name;
			this.looping = looping;
			this.mixDuration = mix;
			this.mixTime = 0;
			this.delay = delay;
			this.time = 0;
			/** Time before the last update, for event firing (negative so time-0 events fire). */
			this.lastTime = -1;
			/** True until the first update, so events at time 0 fire once. */
			this.fresh = true;
			this.alpha = 1;
			this.timeScale = 1;
			/** The entry being faded out. */
			this.previous = null;
			this.queue = [];
		}
		/** Mix progress in [0, 1]: how much this entry has replaced the previous one. */
		mix() {
			return this.mixDuration > 0 ? Math.min(1, this.mixTime / this.mixDuration) : 1;
		}
	};
	/** Plays animations on a skeleton: tracks, crossfades, queues and events. */
	var AnimationState = class {
		constructor() {
			/** Track entries by track index (holes are empty tracks). */
			this.tracks = [];
			/** Playback speed multiplier for every track. */
			this.speed = 1;
			this.listeners = [];
			/** Seconds since the last `apply`, simulated by physics constraints then. */
			this.physicsDelta = 0;
		}
		/**
		* Listens for playback callbacks. A listener may have any of: `start(entry)`, `end(entry)`
		* (replaced or cleared), `complete(entry)` (reached its end; every loop for looping entries)
		* and `event(entry, event)` where event is { name, time, int, float, string, audio, volume,
		* balance }. Returns a function that removes the listener.
		*/
		addListener(listener) {
			this.listeners.push(listener);
			return () => {
				const i = this.listeners.indexOf(listener);
				if (i >= 0) this.listeners.splice(i, 1);
			};
		}
		notify(kind, entry, event) {
			for (const l of this.listeners) l[kind]?.(entry, event);
		}
		/** Base track: starts `name`, crossfading over `mix` seconds. Returns false if not found. */
		play(sk, name, looping, mix = 0) {
			return this.setAnimation(sk, 0, name, looping, mix) !== null;
		}
		/**
		* Starts `name` on `track` now, crossfading from what it played over `mix` seconds and
		* dropping anything queued. Returns the entry, or null if no animation has that name.
		*/
		setAnimation(sk, track, name, looping, mix = 0) {
			const animation = sk.animations.findIndex((a) => a.name === name);
			if (animation < 0) return null;
			const entry = new TrackEntry(track, animation, name, looping, mix, null);
			const current = this.tracks[track];
			if (current) {
				for (const q of current.queue) this.notify("end", q);
				current.queue = [];
				this.replace(current, entry);
			} else {
				this.tracks[track] = entry;
				this.notify("start", entry);
			}
			return entry;
		}
		/**
		* Queues `name` on `track` after the current entry (or the last queued one): when it ends,
		* or `delay` seconds after it starts. Starts right away on an empty track.
		*/
		addAnimation(sk, track, name, looping, mix = 0, delay = null) {
			const current = this.tracks[track];
			if (!current) return this.setAnimation(sk, track, name, looping, mix);
			const animation = sk.animations.findIndex((a) => a.name === name);
			if (animation < 0) return null;
			const entry = new TrackEntry(track, animation, name, looping, mix, delay);
			current.queue.push(entry);
			return entry;
		}
		/** Stops a track (its animation stops affecting the pose). */
		clearTrack(track) {
			const current = this.tracks[track];
			if (!current) return;
			for (const e of [
				current.previous,
				current,
				...current.queue
			]) if (e) this.notify("end", e);
			this.tracks[track] = void 0;
		}
		stop() {
			this.tracks.forEach((_, i) => this.clearTrack(i));
			this.tracks = [];
		}
		/** The base track's entry (kept for simple use: `state.current.time`). */
		get current() {
			return this.tracks[0] ?? null;
		}
		currentTime() {
			return this.current ? this.current.time : null;
		}
		replace(from, to) {
			if (from.previous) this.notify("end", from.previous);
			from.previous = null;
			to.previous = to.mixDuration > 0 ? from : null;
			if (!to.previous) this.notify("end", from);
			this.tracks[to.track] = to;
			this.notify("start", to);
		}
		/** Advances time by `dt` seconds, starting queued entries and firing events. */
		update(sk, dt) {
			if (typeof sk === "number") [sk, dt] = [null, sk];
			dt *= this.speed;
			this.physicsDelta += dt;
			for (const entry of [...this.tracks]) {
				if (!entry) continue;
				this.advance(sk, entry, dt);
				const next = entry.queue[0];
				if (next && sk) {
					const anim = sk.animations[entry.animation];
					const start = next.delay ?? Math.max(0, (anim?.duration ?? 0) - next.mixDuration);
					if (entry.time >= start) {
						entry.queue.shift();
						next.queue = entry.queue;
						entry.queue = [];
						next.time = Math.max(0, entry.time - start);
						next.mixTime = next.time;
						next.lastTime = -1;
						next.fresh = false;
						this.replace(entry, next);
						this.fireEvents(sk, next);
					}
				}
			}
		}
		advance(sk, entry, dt) {
			const step = dt * entry.timeScale;
			entry.lastTime = entry.fresh ? -1 : entry.time;
			entry.fresh = false;
			entry.time += step;
			entry.mixTime += step;
			if (sk) this.fireEvents(sk, entry);
			if (entry.previous) {
				entry.previous.lastTime = entry.previous.time;
				entry.previous.time += dt * entry.previous.timeScale;
				if (sk) this.fireEvents(sk, entry.previous);
				if (entry.mixTime >= entry.mixDuration) {
					this.notify("end", entry.previous);
					entry.previous = null;
				}
			}
		}
		/** Fires the events and completions between an entry's last and current time. */
		fireEvents(sk, entry) {
			const anim = sk.animations[entry.animation];
			if (!anim) return;
			const d = anim.duration;
			const from = entry.lastTime;
			const to = entry.time;
			if (to < from) return;
			const fire = (t0, t1, loop) => {
				for (const e of anim.events) if (e.time > t0 && e.time <= t1) this.notify("event", entry, eventData(sk, e, loop));
			};
			if (!entry.looping || d <= 0) {
				fire(from, Math.min(to, d), 0);
				if (from < d && to >= d) this.notify("complete", entry);
				return;
			}
			const startLoop = Math.floor(Math.max(from, 0) / d);
			const endLoop = Math.floor(to / d);
			for (let loop = startLoop; loop <= endLoop; loop++) {
				fire(loop === startLoop ? from - loop * d : -1, loop === endLoop ? to - loop * d : d, loop);
				if (loop < endLoop) this.notify("complete", entry);
			}
		}
		/** Resets `pose` to setup, applies every track in order and updates world transforms. */
		apply(sk, pose) {
			pose.reset(sk);
			pose.physicsDelta = this.physicsDelta;
			this.physicsDelta = 0;
			for (const entry of this.tracks) {
				if (!entry) continue;
				const layer = entry.track === 0 ? 1 : entry.alpha;
				if (entry.previous) applyEntry(sk, pose, entry.previous, layer * entry.previous.alpha);
				applyEntry(sk, pose, entry, (entry.previous ? entry.mix() : 1) * (entry.track === 0 ? entry.alpha : layer));
			}
			pose.updateWorld(sk);
		}
	};
	/** An event key merged with its definition (keys override the definition's values). */
	function eventData(sk, key, loop) {
		const def = sk.events.find((e) => e.name === key.name) ?? {};
		return {
			name: key.name,
			time: key.time,
			loop,
			int: key.int ?? def.int ?? 0,
			float: key.float ?? def.float ?? 0,
			string: key.string ?? def.string ?? null,
			audio: def.audio ?? null,
			volume: key.volume ?? def.volume ?? 1,
			balance: key.balance ?? def.balance ?? 0
		};
	}
	function remEuclid(a, b) {
		return (a % b + b) % b;
	}
	function applyEntry(sk, pose, entry, alpha) {
		const anim = sk.animations[entry.animation];
		if (!anim || alpha <= 0) return;
		const time = entry.looping && anim.duration > 0 ? remEuclid(entry.time, anim.duration) : Math.min(entry.time, anim.duration);
		pose.apply(sk, anim, time, Math.min(1, alpha));
	}
	//#endregion
	//#region src/core/clipping.js
	/** Signed area of a flat [x, y, ...] polygon (positive when counter-clockwise, Y up). */
	function signedArea(p) {
		let a = 0;
		for (let i = 0, n = p.length; i < n; i += 2) {
			const j = (i + 2) % n;
			a += p[i] * p[j + 1] - p[j] * p[i + 1];
		}
		return a / 2;
	}
	/** Ear-clipping triangulation of a simple polygon; returns counter-clockwise triangles. */
	function triangulate(polygon) {
		let p = polygon.slice();
		if (signedArea(p) < 0) {
			const r = [];
			for (let i = p.length - 2; i >= 0; i -= 2) r.push(p[i], p[i + 1]);
			p = r;
		}
		const idx = [];
		for (let i = 0; i < p.length / 2; i++) idx.push(i);
		const x = (i) => p[2 * i];
		const y = (i) => p[2 * i + 1];
		const cross = (a, b, c) => (x(b) - x(a)) * (y(c) - y(a)) - (y(b) - y(a)) * (x(c) - x(a));
		const inside = (a, b, c, q) => cross(a, b, q) >= 0 && cross(b, c, q) >= 0 && cross(c, a, q) >= 0;
		const out = [];
		let guard = 0;
		while (idx.length > 3 && guard++ < 1e4) {
			let clipped = false;
			for (let k = 0; k < idx.length; k++) {
				const a = idx[(k + idx.length - 1) % idx.length];
				const b = idx[k];
				const c = idx[(k + 1) % idx.length];
				if (cross(a, b, c) <= 0) continue;
				if (idx.some((q) => q !== a && q !== b && q !== c && inside(a, b, c, q))) continue;
				out.push([
					x(a),
					y(a),
					x(b),
					y(b),
					x(c),
					y(c)
				]);
				idx.splice(k, 1);
				clipped = true;
				break;
			}
			if (!clipped) break;
		}
		if (idx.length === 3) out.push(idx.flatMap((i) => [x(i), y(i)]));
		return out;
	}
	/**
	* Clips a convex polygon of vertices [{x, y, u, v}] against a counter-clockwise convex triangle
	* (Sutherland-Hodgman). Returns the clipped polygon (possibly empty).
	*/
	function clipConvex(poly, tri) {
		let out = poly;
		for (let e = 0; e < 3 && out.length; e++) {
			const ax = tri[2 * e];
			const ay = tri[2 * e + 1];
			const bx = tri[(2 * e + 2) % 6];
			const by = tri[(2 * e + 3) % 6];
			const side = (p) => (bx - ax) * (p.y - ay) - (by - ay) * (p.x - ax);
			const input = out;
			out = [];
			for (let i = 0; i < input.length; i++) {
				const p = input[i];
				const q = input[(i + 1) % input.length];
				const sp = side(p);
				const sq = side(q);
				if (sp >= 0) out.push(p);
				if (sp >= 0 !== sq >= 0) {
					const t = sp / (sp - sq);
					out.push({
						x: p.x + (q.x - p.x) * t,
						y: p.y + (q.y - p.y) * t,
						u: p.u + (q.u - p.u) * t,
						v: p.v + (q.v - p.v) * t
					});
				}
			}
		}
		return out;
	}
	/** An active clipping region: triangles of the clip polygon in world space. */
	var Clipper = class {
		/** @param {number[]} polygon world vertices [x, y, ...] */
		constructor(polygon) {
			this.triangles = triangulate(polygon);
		}
		/**
		* Clips a triangle mesh. `positions` and `uvs` are flat [x, y, ...] / [u, v, ...] arrays,
		* `triangles` vertex indices. Calls `emit(positions, uvs, triangles)` with the clipped mesh.
		*/
		clip(positions, uvs, triangles, emit) {
			const outP = [];
			const outUv = [];
			const outT = [];
			const vertex = (i) => ({
				x: positions[2 * i],
				y: positions[2 * i + 1],
				u: uvs[2 * i],
				v: uvs[2 * i + 1]
			});
			for (let t = 0; t + 2 < triangles.length; t += 3) {
				let tri = [
					vertex(triangles[t]),
					vertex(triangles[t + 1]),
					vertex(triangles[t + 2])
				];
				if ((tri[1].x - tri[0].x) * (tri[2].y - tri[0].y) - (tri[1].y - tri[0].y) * (tri[2].x - tri[0].x) < 0) tri = [
					tri[0],
					tri[2],
					tri[1]
				];
				for (const clip of this.triangles) {
					const poly = clipConvex(tri, clip);
					if (poly.length < 3) continue;
					const base = outP.length / 2;
					for (const p of poly) {
						outP.push(p.x, p.y);
						outUv.push(p.u, p.v);
					}
					for (let k = 1; k + 1 < poly.length; k++) outT.push(base, base + k, base + k + 1);
				}
			}
			if (outT.length) emit(outP, outUv, outT);
		}
	};
	//#endregion
	//#region src/core/interop.js
	/** True when `obj` looks like a skeleton JSON file. */
	function isSkeletonJson(obj) {
		return !!obj && typeof obj === "object" && !!obj.skeleton && typeof obj.skeleton === "object" && Array.isArray(obj.bones);
	}
	function hexToColor(hex, def) {
		if (typeof hex !== "string" || !/^[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$/.test(hex)) return def.slice();
		const c = [];
		for (let i = 0; i < hex.length; i += 2) c.push(parseInt(hex.slice(i, i + 2), 16) / 255);
		if (c.length === 3 && def.length === 4) c.push(1);
		return c;
	}
	function colorToHex(c, n = c.length) {
		return c.slice(0, n).map((v) => Math.round(Math.min(1, Math.max(0, v)) * 255).toString(16).padStart(2, "0")).join("");
	}
	/** Name of the skeleton header field holding the format version (fixed by the file format). */
	const VERSION_FIELD = "spine";
	const WHITE = [
		1,
		1,
		1,
		1
	];
	const DEFAULT_ATTACHMENT_COLORS = {
		boundingbox: "60F000FF",
		path: "FF7F00FF",
		point: "F1F100FF",
		clipping: "CE3A3AFF"
	};
	const KNOWN_ATTACHMENT_FIELDS = /* @__PURE__ */ new Set([
		"type",
		"name",
		"path",
		"x",
		"y",
		"rotation",
		"scaleX",
		"scaleY",
		"width",
		"height",
		"color",
		"uvs",
		"triangles",
		"hull",
		"edges",
		"vertices",
		"vertexCount",
		"parent",
		"source",
		"skin",
		"deform",
		"timelines",
		"closed",
		"constantSpeed",
		"lengths",
		"end",
		"sequence"
	]);
	const rest = (o, known) => {
		const out = {};
		for (const [k, v] of Object.entries(o)) if (!known.has(k)) out[k] = v;
		return Object.keys(out).length ? out : void 0;
	};
	const clone = (v) => v === void 0 ? void 0 : JSON.parse(JSON.stringify(v));
	const entries = (o) => o && typeof o === "object" ? Object.entries(o) : [];
	function versionOf(obj) {
		const v = String(obj.skeleton?.["spine"] ?? "3.8");
		const [major, minor] = v.split(".").map(Number);
		return {
			text: v,
			major: major || 3,
			minor: minor || 0
		};
	}
	/** Splits a packed vertex array into unweighted floats or per-vertex weights. */
	function decodeVertices(vertices, count) {
		if (!Array.isArray(vertices)) return {
			vertices: [],
			weights: null
		};
		if (vertices.length <= count * 2) return {
			vertices: vertices.slice(),
			weights: null
		};
		const weights = [];
		for (let i = 0; i < vertices.length && weights.length < count;) {
			const n = vertices[i++];
			const v = [];
			for (let j = 0; j < n; j++) v.push({
				bone: vertices[i++],
				x: vertices[i++],
				y: vertices[i++],
				weight: vertices[i++]
			});
			weights.push(v);
		}
		return {
			vertices: null,
			weights
		};
	}
	function encodeVertices(att) {
		if (!att.weights) return (att.vertices ?? []).slice();
		const out = [];
		for (const v of att.weights) {
			out.push(v.length);
			for (const w of v) out.push(w.bone, w.x, w.y, w.weight);
		}
		return out;
	}
	/**
	* Converts a parsed skeleton JSON file into a Rigby2D Skeleton. Returns { skeleton, warnings }.
	* `name` becomes the skeleton name (the format does not store one).
	*/
	function readSkeletonJson(obj, name = "skeleton") {
		if (!isSkeletonJson(obj)) throw new Error("not a skeleton JSON file");
		const v4 = versionOf(obj).major >= 4;
		const warnings = [];
		const sk = new Skeleton();
		sk.name = name;
		const { [VERSION_FIELD]: version_, ...header } = obj.skeleton;
		sk.header = {
			version: version_ ?? null,
			...clone(header)
		};
		if (typeof header.fps === "number" && header.fps > 0) sk.settings.fps = header.fps;
		for (const key of Object.keys(obj)) if (![
			"skeleton",
			"bones",
			"slots",
			"constraints",
			"ik",
			"transform",
			"path",
			"physics",
			"skins",
			"events",
			"animations"
		].includes(key)) sk.extra[key] = clone(obj[key]);
		const boneIndex = /* @__PURE__ */ new Map();
		sk.bones = obj.bones.map((b, i) => {
			boneIndex.set(b.name, i);
			const parent = b.parent === void 0 ? null : boneIndex.get(b.parent);
			if (parent === void 0) throw new Error(`bone '${b.name}' references unknown parent '${b.parent}'`);
			const bone = makeBone(b.name, parent, {
				x: b.x ?? 0,
				y: b.y ?? 0,
				rotation: b.rotation ?? 0,
				scale_x: b.scaleX ?? 1,
				scale_y: b.scaleY ?? 1,
				shear_x: b.shearX ?? 0,
				shear_y: b.shearY ?? 0
			}, b.length ?? 0);
			const inherit = b.inherit ?? b.transform ?? "normal";
			bone.inherit = INHERIT_MODES.includes(inherit) ? inherit : "normal";
			bone.skinRequired = !!b.skin;
			bone.color = b.color ?? null;
			const extra = rest(b, /* @__PURE__ */ new Set([
				"name",
				"parent",
				"length",
				"x",
				"y",
				"rotation",
				"scaleX",
				"scaleY",
				"shearX",
				"shearY",
				"inherit",
				"transform",
				"skin",
				"color"
			]));
			if (extra) bone.extra = extra;
			return bone;
		});
		const bone = (n) => {
			const i = boneIndex.get(n);
			if (i === void 0) throw new Error(`unknown bone '${n}'`);
			return i;
		};
		const slotIndex = /* @__PURE__ */ new Map();
		sk.slots = (obj.slots ?? []).map((s, i) => {
			slotIndex.set(s.name, i);
			const slot = {
				name: s.name,
				bone: bone(s.bone),
				attachments: [],
				attachment: s.attachment ?? null,
				color: hexToColor(s.color, WHITE),
				dark: s.dark ? hexToColor(s.dark, [
					0,
					0,
					0
				]) : null,
				blend: s.blend ?? "normal"
			};
			const extra = rest(s, /* @__PURE__ */ new Set([
				"name",
				"bone",
				"attachment",
				"color",
				"dark",
				"blend"
			]));
			if (extra) slot.extra = extra;
			return slot;
		});
		const slot = (n) => {
			const i = slotIndex.get(n);
			if (i === void 0) throw new Error(`unknown slot '${n}'`);
			return i;
		};
		const unified = Array.isArray(obj.constraints) ? obj.constraints : null;
		const ikSource = unified ? unified.map((c, i) => ({
			...c,
			order: c.order ?? i
		})).filter((c) => c.type === "ik") : obj.ik ?? [];
		if (unified) {
			const others = unified.map((data, index) => ({
				index,
				data: clone(data)
			})).filter((e) => e.data.type !== "ik");
			if (others.length) sk.extra.constraints = others;
			const skipped = others.filter((e) => ![
				"transform",
				"path",
				"physics",
				"slider"
			].includes(e.data.type)).length;
			if (skipped) warnings.push(`${skipped} constraint(s) of unknown types are kept but not evaluated`);
		}
		sk.ik = ikSource.map((c, i) => {
			const ik = {
				name: c.name,
				order: c.order ?? i,
				skinRequired: !!c.skin,
				bones: (c.bones ?? []).map(bone),
				target: bone(c.target),
				mix: c.mix ?? 1,
				softness: c.softness ?? 0,
				bendPositive: c.bendPositive ?? true,
				compress: !!c.compress,
				stretch: !!c.stretch,
				uniform: !!c.uniform
			};
			const extra = rest(c, /* @__PURE__ */ new Set([
				"type",
				"name",
				"order",
				"skin",
				"bones",
				"target",
				"mix",
				"softness",
				"bendPositive",
				"compress",
				"stretch",
				"uniform"
			]));
			if (extra) ik.extra = extra;
			return ik;
		});
		const ikIndex = new Map(sk.ik.map((c, i) => [c.name, i]));
		for (const key of [
			"transform",
			"path",
			"physics"
		]) if (obj[key]?.length) sk.extra[key] = clone(obj[key]);
		const skins = Array.isArray(obj.skins) ? obj.skins : entries(obj.skins).map(([skinName, attachments]) => ({
			name: skinName,
			attachments
		}));
		for (const skin of skins) {
			const slotEntries = [];
			for (const [slotName, atts] of entries(skin.attachments)) {
				const s = slot(slotName);
				const list = entries(atts).map(([key, a]) => readAttachment$1(key, a, slot));
				if (skin.name === "default") sk.slots[s].attachments.push(...list);
				else slotEntries.push({
					slot: s,
					attachments: list
				});
			}
			if (skin.name === "default") continue;
			const extra = {};
			for (const key of [
				"transform",
				"path",
				"physics"
			]) if (skin[key]) extra[key] = clone(skin[key]);
			const other = rest(skin, /* @__PURE__ */ new Set([
				"name",
				"attachments",
				"bones",
				"ik",
				"transform",
				"path",
				"physics",
				"color"
			]));
			if (other) Object.assign(extra, other);
			sk.skins.push({
				name: skin.name,
				slots: slotEntries,
				bones: (skin.bones ?? []).map(bone),
				ik: (skin.ik ?? []).map((n) => ikIndex.get(n)).filter((i) => i !== void 0),
				color: skin.color ?? null,
				extra
			});
		}
		sk.events = entries(obj.events).map(([eventName, e]) => ({
			name: eventName,
			int: e.int ?? 0,
			float: e.float ?? 0,
			string: e.string ?? null,
			audio: e.audio ?? null,
			volume: e.volume ?? 1,
			balance: e.balance ?? 0
		}));
		const ctx = {
			v4,
			bone,
			slot,
			ikIndex,
			sk,
			warnings
		};
		sk.animations = entries(obj.animations).map(([animName, a]) => readAnimation$1(animName, a, ctx));
		const err = sk.validate();
		if (err) throw new Error(err);
		return {
			skeleton: sk,
			warnings
		};
	}
	function readAttachment$1(key, a, slot) {
		const type = a.type ?? "region";
		const att = {
			name: key,
			type,
			image: a.path ?? a.name ?? key
		};
		if (a.name !== void 0 && a.name !== key) att.sourceName = a.name;
		att.color = hexToColor(a.color, hexToColor(DEFAULT_ATTACHMENT_COLORS[type], WHITE));
		if (a.color !== void 0 && DEFAULT_ATTACHMENT_COLORS[type]) att.colorSet = true;
		if (type === "region" || type === "point") att.offset = {
			x: a.x ?? 0,
			y: a.y ?? 0,
			rotation: a.rotation ?? 0,
			scale_x: a.scaleX ?? 1,
			scale_y: a.scaleY ?? 1,
			shear_x: 0,
			shear_y: 0
		};
		if (type === "region") {
			att.width = a.width ?? 0;
			att.height = a.height ?? 0;
		}
		if (type === "mesh") {
			att.uvs = (a.uvs ?? []).slice();
			att.triangles = (a.triangles ?? []).slice();
			att.hull = a.hull ?? 0;
			att.edges = a.edges ? a.edges.slice() : null;
			att.width = a.width ?? 0;
			att.height = a.height ?? 0;
			Object.assign(att, decodeVertices(a.vertices, att.uvs.length / 2));
		}
		if (type === "linkedmesh") {
			att.parent = a.parent ?? a.source;
			att.skin = a.skin ?? null;
			att.deform = a.deform ?? a.timelines ?? true;
			att.width = a.width ?? 0;
			att.height = a.height ?? 0;
		}
		if (type === "boundingbox" || type === "path" || type === "clipping") {
			att.vertexCount = a.vertexCount ?? 0;
			Object.assign(att, decodeVertices(a.vertices, att.vertexCount));
		}
		if (type === "path") {
			att.closed = !!a.closed;
			att.constantSpeed = a.constantSpeed ?? true;
			att.lengths = (a.lengths ?? []).slice();
		}
		if (type === "clipping") att.end = a.end === void 0 ? null : slot(a.end);
		if (a.sequence !== void 0) att.sequence = clone(a.sequence);
		const extra = rest(a, KNOWN_ATTACHMENT_FIELDS);
		if (extra) att.extra = extra;
		return att;
	}
	/** Reads a key's curve. 3.8 uses normalized values; 4.x per-value absolute control points. */
	function readCurve(key, next, values, nextValues, v4) {
		const c = key.curve;
		if (c === void 0 || c === null) return LINEAR;
		if (c === "stepped") return STEPPED;
		if (typeof c === "number") return { bezier: [
			c,
			key.c2 ?? 0,
			key.c3 ?? 1,
			key.c4 ?? 1
		] };
		if (!Array.isArray(c)) return LINEAR;
		if (!v4 && c.length === 4) return { bezier: c.slice() };
		if (!next) return LINEAR;
		const curve = normalizeCurve(c, key, next, values, nextValues);
		if (curve !== "linear") curve.src = {
			curve: c.slice(),
			t1: key.time ?? 0,
			t2: next.time ?? 0,
			v: values.slice(),
			nv: nextValues.slice()
		};
		return curve;
	}
	function normalizeCurve(c, key, next, values, nextValues) {
		const t1 = key.time ?? 0;
		const dt = (next.time ?? 0) - t1 || 1;
		const beziers = [];
		for (let i = 0; i + 3 < c.length && beziers.length < values.length; i += 4) {
			const v1 = values[beziers.length];
			const dv = nextValues[beziers.length] - v1;
			if (Math.abs(dv) <= 1e-9) {
				beziers.push(null);
				continue;
			}
			beziers.push([
				(c[i] - t1) / dt,
				(c[i + 1] - v1) / dv,
				(c[i + 2] - t1) / dt,
				(c[i + 3] - v1) / dv
			]);
		}
		if (!beziers.length) return LINEAR;
		const known = beziers.filter(Boolean);
		if (!known.length) return { bezier: [
			(c[0] - t1) / dt,
			0,
			(c[2] - t1) / dt,
			1
		].map(round5) };
		const shared = known.every((b) => b.every((v, i) => Math.abs(v - known[0][i]) < 1e-4));
		if (beziers.length === 1 || shared) return { bezier: known[0].map(round5) };
		return { beziers: beziers.map((b) => (b ?? known[0]).map(round5)) };
	}
	const round5 = (v) => Math.round(v * 1e5) / 1e5;
	/** Reads a list of keys with numeric values (one or more per key). */
	function readNumericKeys(list, valuesOf, v4) {
		const keys = list ?? [];
		return keys.map((k, i) => {
			const values = valuesOf(k);
			const next = keys[i + 1];
			const curve = readCurve(k, next, values, next ? valuesOf(next) : values, v4);
			return makeKey(k.time ?? 0, values.length === 1 ? values[0] : values, curve);
		});
	}
	function readAnimation$1(name, a, { v4, bone, slot, ikIndex, sk, warnings }) {
		const anim = new Animation(name, 0);
		const val = (k, field, def) => k[field] ?? def;
		for (const [boneName, timelines] of entries(a.bones)) {
			const tl = emptyBoneTimeline(bone(boneName));
			for (const [kind, keys] of entries(timelines)) switch (kind) {
				case "rotate":
					tl.rotate = readNumericKeys(keys, (k) => [k.value ?? k.angle ?? 0], v4);
					break;
				case "translate":
					tl.translate = readNumericKeys(keys, (k) => [val(k, "x", 0), val(k, "y", 0)], v4);
					break;
				case "scale":
					tl.scale = readNumericKeys(keys, (k) => [val(k, "x", 1), val(k, "y", 1)], v4);
					break;
				case "shear":
					tl.shear = readNumericKeys(keys, (k) => [val(k, "x", 0), val(k, "y", 0)], v4);
					break;
				case "translatex":
				case "translatey":
				case "scalex":
				case "scaley":
				case "shearx":
				case "sheary": {
					const channel = {
						translatex: "translateX",
						translatey: "translateY",
						scalex: "scaleX",
						scaley: "scaleY",
						shearx: "shearX",
						sheary: "shearY"
					}[kind];
					const def = kind.startsWith("scale") ? 1 : 0;
					tl[channel] = readNumericKeys(keys, (k) => [k.value ?? def], v4);
					break;
				}
				case "inherit":
				case "transform":
					tl.inherit = (keys ?? []).map((k) => makeKey(k.time ?? 0, k.inherit ?? k.value ?? "normal", STEPPED));
					break;
				default:
					(anim.extra.bones ??= {})[boneName] = {
						...anim.extra.bones?.[boneName] ?? {},
						[kind]: clone(keys)
					};
					warnings.push(`animation '${name}': unsupported bone timeline '${kind}' kept as-is`);
			}
			anim.bones.push(tl);
		}
		for (const [slotName, timelines] of entries(a.slots)) {
			const tl = emptySlotTimeline(slot(slotName));
			for (const [kind, keys] of entries(timelines)) switch (kind) {
				case "attachment":
					tl.attachment = (keys ?? []).map((k) => makeKey(k.time ?? 0, k.name ?? null, STEPPED));
					break;
				case "color":
				case "rgba":
					tl.color = readNumericKeys(keys, (k) => hexToColor(k.color, WHITE), v4);
					break;
				case "rgb":
					tl.rgb = readNumericKeys(keys, (k) => hexToColor(k.color, [
						1,
						1,
						1
					]), v4);
					break;
				case "alpha":
					tl.alpha = readNumericKeys(keys, (k) => [k.value ?? 1], v4);
					break;
				case "twoColor":
				case "rgba2":
					tl.rgba2 = readNumericKeys(keys, (k) => [...hexToColor(k.light, WHITE), ...hexToColor(k.dark, [
						0,
						0,
						0
					])], v4);
					break;
				case "rgb2":
					tl.rgb2 = readNumericKeys(keys, (k) => [...hexToColor(k.light, [
						1,
						1,
						1
					]), ...hexToColor(k.dark, [
						0,
						0,
						0
					])], v4);
					break;
				default:
					(anim.extra.slots ??= {})[slotName] = {
						...anim.extra.slots?.[slotName] ?? {},
						[kind]: clone(keys)
					};
					warnings.push(`animation '${name}': unsupported slot timeline '${kind}' kept as-is`);
			}
			anim.slots.push(tl);
		}
		const readDeform = (skinName, slotName, attName, keys) => {
			anim.deform.push({
				skin: skinName === "default" ? null : skinName,
				slot: slot(slotName),
				attachment: attName,
				keys: (keys ?? []).map((k, i) => {
					const next = keys[i + 1];
					return makeKey(k.time ?? 0, {
						offset: k.offset ?? 0,
						vertices: (k.vertices ?? []).slice()
					}, readCurve(k, next, [0], [1], v4));
				})
			});
		};
		for (const [skinName, slots] of entries(a.deform)) for (const [slotName, atts] of entries(slots)) for (const [attName, keys] of entries(atts)) readDeform(skinName, slotName, attName, keys);
		for (const [skinName, slots] of entries(a.attachments)) for (const [slotName, atts] of entries(slots)) for (const [attName, timelines] of entries(atts)) {
			if (timelines.deform) readDeform(skinName, slotName, attName, timelines.deform);
			const others = rest(timelines, /* @__PURE__ */ new Set(["deform"]));
			if (others) (((anim.extra.attachments ??= {})[skinName] ??= {})[slotName] ??= {})[attName] = clone(others);
		}
		anim.drawOrder = (a.drawOrder ?? a.draworder ?? []).map((k) => makeKey(k.time ?? 0, k.offsets ? k.offsets.map((o) => ({
			slot: slot(o.slot),
			offset: o.offset ?? 0
		})) : null, STEPPED));
		anim.events = (a.events ?? []).map((e) => ({
			...clone(e),
			time: e.time ?? 0
		}));
		for (const [ikName, keys] of entries(a.ik)) {
			const constraint = ikIndex.get(ikName);
			if (constraint === void 0) continue;
			anim.ik.push({
				constraint,
				keys: (keys ?? []).map((k) => {
					const value = {
						mix: k.mix ?? 1,
						softness: k.softness ?? 0,
						bendPositive: k.bendPositive ?? true,
						compress: !!k.compress,
						stretch: !!k.stretch
					};
					if (k.curve !== void 0) value.curve = clone(k.curve);
					return makeKey(k.time ?? 0, value, LINEAR);
				})
			});
		}
		for (const key of [
			"transform",
			"path",
			"physics"
		]) if (a[key]) anim.extra[key] = clone(a[key]);
		const unknown = rest(a, /* @__PURE__ */ new Set([
			"bones",
			"slots",
			"deform",
			"attachments",
			"drawOrder",
			"draworder",
			"events",
			"ik",
			"transform",
			"path",
			"physics"
		]));
		if (unknown) Object.assign(anim.extra, unknown);
		anim.duration = lastTime(a, anim);
		return anim;
	}
	function lastTime(raw, anim) {
		let max = anim.lastKeyTime();
		const scan = (v) => {
			if (Array.isArray(v)) {
				for (const k of v) if (k && typeof k === "object" && typeof k.time === "number") max = Math.max(max, k.time);
				v.forEach(scan);
			} else if (v && typeof v === "object") Object.values(v).forEach(scan);
		};
		for (const key of [
			"transform",
			"path",
			"physics",
			"attachments"
		]) scan(raw[key]);
		return max;
	}
	/** JSON output rounds to 5 decimals; binary output keeps full float precision. */
	let round = (v) => Math.round(v * 1e5) / 1e5;
	/** Writes a key's curve in file form (`values`/`nextValues` are the key's numeric values). */
	function writeCurve(key, next, values, nextValues, v4, out) {
		const c = key.curve;
		if (c === "stepped") {
			out.curve = "stepped";
			return;
		}
		if (c === "linear" || !next || !bezierFor(c)) return;
		const src = c.src;
		const same = (a, b) => a.length === b.length && a.every((x, i) => Math.abs(x - b[i]) < 1e-6);
		if (v4 && src && Math.abs(src.t1 - key.time) < 1e-6 && Math.abs(src.t2 - next.time) < 1e-6 && same(src.v, values) && same(src.nv, nextValues)) {
			out.curve = src.curve.slice();
			return;
		}
		if (!v4) {
			const [x1, y1, x2, y2] = bezierFor(c, 0);
			out.curve = round(x1);
			if (y1 !== 0) out.c2 = round(y1);
			if (x2 !== 1) out.c3 = round(x2);
			if (y2 !== 1) out.c4 = round(y2);
			return;
		}
		const t1 = key.time;
		const dt = next.time - t1;
		const arr = [];
		values.forEach((v1, i) => {
			const [x1, y1, x2, y2] = bezierFor(c, i);
			const dv = nextValues[i] - v1;
			arr.push(round(t1 + x1 * dt), round(v1 + y1 * dv), round(t1 + x2 * dt), round(v1 + y2 * dv));
		});
		out.curve = arr;
	}
	function writeNumericKeys(keys, toValues, toFields, v4, toNextValues = toValues) {
		return keys.map((k, i) => {
			const next = keys[i + 1];
			const values = toValues(k.value);
			const out = {};
			if (!v4 || k.time !== 0) out.time = round(k.time);
			Object.assign(out, toFields(k.value));
			writeCurve(k, next, values, next ? toNextValues(next.value) : values, v4, out);
			return out;
		});
	}
	const asArray = (v) => Array.isArray(v) ? v : [v];
	const TRANSFORM_KEYS = [
		[
			"rotate",
			"rotation",
			"mixRotate"
		],
		[
			"x",
			"x",
			"mixX"
		],
		[
			"y",
			"y",
			"mixY"
		],
		[
			"scaleX",
			"scaleX",
			"mixScaleX"
		],
		[
			"scaleY",
			"scaleY",
			"mixScaleY"
		],
		[
			"shearY",
			"shearY",
			"mixShearY"
		]
	];
	/**
	* A constraint in the 4.3 layout converted to the 4.2 (`v42`) or 3.8 layout, or null when that
	* version has no such constraint. `warn` reports anything the older layout cannot express.
	*/
	function legacyConstraint(data, v42, warn) {
		const { type, ...d } = data;
		if (type === "slider" || type === "physics" && !v42) {
			warn(`${type} constraints need format 4.${type === "slider" ? 3 : 2}; left out`);
			return null;
		}
		if (type === "physics") return d;
		const mix = (key, fallback = 1) => d[key] ?? fallback;
		if (type === "path") {
			const out = {
				name: d.name,
				...d.skin ? { skin: true } : {},
				bones: d.bones,
				target: d.slot ?? d.target
			};
			for (const key of [
				"positionMode",
				"spacingMode",
				"rotateMode",
				"rotation",
				"position",
				"spacing"
			]) if (d[key] !== void 0) out[key] = d[key];
			if (v42) Object.assign(out, {
				mixRotate: mix("mixRotate"),
				mixX: mix("mixX"),
				mixY: mix("mixY", mix("mixX"))
			});
			else {
				out.rotateMix = mix("mixRotate");
				out.translateMix = mix("mixX");
				if (mix("mixY", mix("mixX")) !== out.translateMix) warn("3.8 has one translate mix; mix Y was dropped");
			}
			return out;
		}
		const props = d.properties ?? Object.fromEntries(TRANSFORM_KEYS.map(([p]) => [p, { to: { [p]: {} } }]));
		const mapped = /* @__PURE__ */ new Set();
		for (const [from, entry] of Object.entries(props)) for (const [to, t] of Object.entries(entry.to ?? {})) {
			if (to !== from || (entry.offset ?? 0) !== 0 || (t.offset ?? 0) !== 0 || (t.scale ?? 1) !== 1) warn(`property mapping ${from} -> ${to} was simplified`);
			mapped.add(to);
		}
		if ((d.localSource ?? false) !== (d.localTarget ?? false)) warn("local source and local target differ; using local target");
		if (d.clamp) warn("clamp is not supported before 4.3; left out");
		const out = {
			name: d.name,
			...d.skin ? { skin: true } : {},
			bones: d.bones,
			target: d.source ?? d.target
		};
		for (const [, offset] of TRANSFORM_KEYS) if (d[offset]) out[offset] = d[offset];
		const mixOf = (prop, key) => mapped.has(prop) ? mix(key) : 0;
		if (v42) for (const [prop, , key] of TRANSFORM_KEYS) out[key] = mixOf(prop, key);
		else {
			out.rotateMix = mixOf("rotate", "mixRotate");
			out.translateMix = mixOf("x", "mixX");
			out.scaleMix = mixOf("scaleX", "mixScaleX");
			out.shearMix = mixOf("shearY", "mixShearY");
		}
		if (d.localTarget ?? d.local) out.local = true;
		if (d.additive ?? d.relative) out.relative = true;
		return out;
	}
	/** Axis-aligned bounds of the setup pose (stored in the skeleton header). */
	function setupBounds(sk) {
		const pose = new Pose(sk);
		let [x0, y0, x1, y1] = [
			Infinity,
			Infinity,
			-Infinity,
			-Infinity
		];
		const add = (positions) => {
			for (let i = 0; i + 1 < positions.length; i += 2) {
				x0 = Math.min(x0, positions[i]);
				y0 = Math.min(y0, positions[i + 1]);
				x1 = Math.max(x1, positions[i]);
				y1 = Math.max(y1, positions[i + 1]);
			}
		};
		let clipper = null;
		let clipEnd = null;
		const quads = new Map(pose.quads(sk).map((q) => [q.slot, q]));
		for (const i of pose.drawOrder) {
			const att = pose.slotAttachment(sk, i);
			if (att?.type === "clipping") {
				clipper = new Clipper(pose.worldVertices(sk, i, att));
				clipEnd = att.end === i ? null : att.end ?? null;
			} else if (quads.has(i)) {
				const q = quads.get(i);
				const positions = q.positions.flat();
				const triangles = q.kind === "mesh" ? q.triangles : [
					0,
					1,
					2,
					0,
					2,
					3
				];
				if (clipper) clipper.clip(positions, new Array(positions.length).fill(0), triangles, (p) => add(p));
				else add(positions);
			}
			if (clipper && clipEnd === i) clipper = null;
		}
		return Number.isFinite(x0) ? {
			x: round(x0),
			y: round(y0),
			width: round(x1 - x0),
			height: round(y1 - y0)
		} : {
			x: 0,
			y: 0,
			width: 0,
			height: 0
		};
	}
	/**
	* Converts a Rigby2D Skeleton to a skeleton JSON object. `version` is "3.8" or "4.2".
	* Returns { json, warnings }.
	*/
	function writeSkeletonJson(sk, { version = "3.8", binary = false } = {}) {
		const previous = round;
		if (binary) round = (v) => v;
		let result;
		try {
			result = writeJson(sk, version);
		} finally {
			round = previous;
		}
		if (!binary) stripPrivate(result.json);
		return result;
	}
	function stripPrivate(o) {
		if (Array.isArray(o)) o.forEach(stripPrivate);
		else if (o && typeof o === "object") for (const k of Object.keys(o)) if (k.startsWith("_")) delete o[k];
		else stripPrivate(o[k]);
	}
	function writeJson(sk, version) {
		const v4 = version.startsWith("4");
		const minor = Number(version.split(".")[1] ?? 0);
		const v42 = v4 && minor >= 2;
		const v43 = v4 && minor >= 3;
		const warnings = [];
		const boneName = (i) => sk.bones[i].name;
		const slotName = (i) => sk.slots[i].name;
		const header = { ...clone(sk.header) ?? {} };
		delete header.version;
		const fps = sk.settings?.fps ?? 30;
		if (fps !== 30) header.fps = fps;
		else delete header.fps;
		const keptVersion = sk.header?.version && String(sk.header.version).startsWith(version) ? sk.header.version : `${version}.0`;
		const bounds = setupBounds(sk);
		const hasStored = [
			"x",
			"y",
			"width",
			"height"
		].every((k) => typeof header[k] === "number");
		const empty = bounds.width === 0 && bounds.height === 0;
		const tolerance = Math.max(2, .01 * Math.max(bounds.width, bounds.height));
		const fits = hasStored && bounds.x >= header.x - tolerance && bounds.y >= header.y - tolerance && bounds.x + bounds.width <= header.x + header.width + tolerance && bounds.y + bounds.height <= header.y + header.height + tolerance;
		const stored = hasStored && (empty || fits);
		const json = { skeleton: {
			hash: "",
			...header,
			[VERSION_FIELD]: keptVersion,
			...stored ? {} : bounds
		} };
		json.bones = sk.bones.map((b) => {
			const o = { name: b.name };
			if (b.parent !== null) o.parent = boneName(b.parent);
			if (b.length) o.length = round(b.length);
			const t = b.setup;
			if (t.x) o.x = round(t.x);
			if (t.y) o.y = round(t.y);
			if (t.rotation) o.rotation = round(t.rotation);
			if (t.scale_x !== 1) o.scaleX = round(t.scale_x);
			if (t.scale_y !== 1) o.scaleY = round(t.scale_y);
			if (t.shear_x) o.shearX = round(t.shear_x);
			if (t.shear_y) o.shearY = round(t.shear_y);
			if (b.inherit && b.inherit !== "normal") o[v42 ? "inherit" : "transform"] = b.inherit;
			if (b.skinRequired) o.skin = true;
			if (b.color) o.color = b.color;
			if (b.extra) Object.assign(o, clone(b.extra));
			return o;
		});
		json.slots = sk.slots.map((s) => {
			const o = {
				name: s.name,
				bone: boneName(s.bone)
			};
			if (s.color.some((c) => c !== 1)) o.color = colorToHex(s.color, 4);
			if (s.dark) o.dark = colorToHex(s.dark, 3);
			if (s.attachment !== null) o.attachment = s.attachment;
			if (s.blend && s.blend !== "normal") o.blend = s.blend;
			if (s.extra) Object.assign(o, clone(s.extra));
			return o;
		});
		if (v43) {
			const all = sk.ik.map((c) => {
				const o = {
					type: "ik",
					name: c.name,
					target: boneName(c.target),
					bones: c.bones.map(boneName)
				};
				if (c.skinRequired) o.skin = true;
				if (c.mix !== 1) o.mix = c.mix;
				if (c.softness) o.softness = c.softness;
				if (!c.bendPositive) o.bendPositive = false;
				if (c.compress) o.compress = true;
				if (c.stretch) o.stretch = true;
				if (c.uniform) o.uniform = true;
				if (c.extra) Object.assign(o, clone(c.extra));
				return {
					order: c.order,
					data: o
				};
			});
			for (const e of sk.extra.constraints ?? []) all.push({
				order: e.index,
				data: clone(e.data)
			});
			for (const key of [
				"transform",
				"path",
				"physics"
			]) for (const c of sk.extra[key] ?? []) all.push({
				order: c.order ?? all.length,
				data: {
					type: key,
					...clone(c)
				}
			});
			if (all.length) json.constraints = all.sort((a, b) => a.order - b.order).map((e) => e.data);
		} else if (sk.ik.length) json.ik = sk.ik.map((c) => {
			const o = {
				name: c.name,
				order: c.order
			};
			if (c.skinRequired) o.skin = true;
			o.bones = c.bones.map(boneName);
			o.target = boneName(c.target);
			if (c.mix !== 1) o.mix = c.mix;
			if (c.softness) o.softness = c.softness;
			o.bendPositive = c.bendPositive;
			if (c.compress) o.compress = true;
			if (c.stretch) o.stretch = true;
			if (c.uniform) o.uniform = true;
			if (c.extra) Object.assign(o, clone(c.extra));
			return o;
		});
		if (!v43) {
			for (const key of [
				"transform",
				"path",
				"physics"
			]) if (sk.extra[key]) json[key] = clone(sk.extra[key]);
			for (const e of sk.extra.constraints ?? []) {
				const converted = legacyConstraint(clone(e.data), v42, (msg) => warnings.push(`constraint '${e.data.name}': ${msg}`));
				if (converted) (json[e.data.type] ??= []).push({
					order: e.index,
					...converted
				});
			}
		}
		const writeAttachments = (list) => {
			const out = {};
			for (const a of list) out[a.name] = writeAttachment(a, slotName, v43);
			return out;
		};
		const defaultSkin = {
			name: "default",
			attachments: {}
		};
		sk.slots.forEach((s) => {
			if (s.attachments.length) defaultSkin.attachments[s.name] = writeAttachments(s.attachments);
		});
		json.skins = [defaultSkin];
		for (const skin of sk.skins) {
			const o = {
				name: skin.name,
				attachments: {}
			};
			for (const e of skin.slots) o.attachments[slotName(e.slot)] = writeAttachments(e.attachments);
			if (skin.bones.length) o.bones = skin.bones.map(boneName);
			if (skin.ik.length) o.ik = skin.ik.map((i) => sk.ik[i]?.name).filter(Boolean);
			if (skin.color) o.color = skin.color;
			Object.assign(o, clone(skin.extra) ?? {});
			json.skins.push(o);
		}
		if (sk.events.length) {
			json.events = {};
			for (const e of sk.events) {
				const o = {};
				if (e.int) o.int = e.int;
				if (e.float) o.float = e.float;
				if (e.string !== null) o.string = e.string;
				if (e.audio !== null) {
					o.audio = e.audio;
					if (e.volume !== 1) o.volume = e.volume;
					if (e.balance) o.balance = e.balance;
				}
				json.events[e.name] = o;
			}
		}
		json.animations = {};
		for (const anim of sk.animations) json.animations[anim.name] = writeAnimation(anim, sk, {
			v4,
			v42,
			boneName,
			slotName,
			warnings
		});
		for (const [k, v] of Object.entries(sk.extra)) if (![
			"transform",
			"path",
			"physics",
			"constraints"
		].includes(k)) json[k] = clone(v);
		return {
			json,
			warnings
		};
	}
	function writeAttachment(a, slotName, v43) {
		const o = {};
		if (a.type !== "region") o.type = a.type;
		if (a.sourceName !== void 0) o.name = a.sourceName;
		if (a.image !== (a.sourceName ?? a.name)) o.path = a.image;
		if (a.offset) {
			if (a.offset.x) o.x = round(a.offset.x);
			if (a.offset.y) o.y = round(a.offset.y);
			if (a.offset.scale_x !== 1) o.scaleX = round(a.offset.scale_x);
			if (a.offset.scale_y !== 1) o.scaleY = round(a.offset.scale_y);
			if (a.offset.rotation) o.rotation = round(a.offset.rotation);
		}
		if (a.type === "mesh") {
			o.uvs = a.uvs.slice();
			o.triangles = a.triangles.slice();
			o.vertices = encodeVertices(a);
			o.hull = a.hull;
			if (a.edges) o.edges = a.edges.slice();
		}
		if (a.type === "linkedmesh") {
			if (a.skin) o.skin = a.skin;
			o[v43 ? "source" : "parent"] = a.parent;
			if (a.deform === false) o[v43 ? "timelines" : "deform"] = false;
		}
		if (a.type === "boundingbox" || a.type === "path" || a.type === "clipping") {
			o.vertexCount = a.vertexCount;
			o.vertices = encodeVertices(a);
		}
		if (a.type === "path") {
			if (a.closed) o.closed = true;
			if (!a.constantSpeed) o.constantSpeed = false;
			o.lengths = a.lengths.slice();
		}
		if (a.type === "clipping" && a.end !== null && a.end !== void 0) o.end = slotName(a.end);
		if (a.width !== void 0 && (a.type === "region" || a.width)) o.width = round(a.width);
		if (a.height !== void 0 && (a.type === "region" || a.height)) o.height = round(a.height);
		const def = hexToColor(DEFAULT_ATTACHMENT_COLORS[a.type], WHITE);
		if (a.color && (a.colorSet || a.color.some((c, i) => Math.abs(c - def[i]) > .001))) o.color = colorToHex(a.color, 4);
		if (a.sequence !== void 0) o.sequence = clone(a.sequence);
		if (a.extra) Object.assign(o, clone(a.extra));
		return o;
	}
	function writeAnimation(anim, sk, { v4, boneName, slotName, warnings }) {
		const out = {};
		const xy = (def) => (v) => {
			const o = {};
			if (round(v[0]) !== def) o.x = round(v[0]);
			if (round(v[1]) !== def) o.y = round(v[1]);
			return o;
		};
		const single = (field, def) => (v) => round(v) !== def ? { [field]: round(v) } : {};
		for (const tl of anim.bones) {
			const o = {};
			if (tl.rotate.length) o.rotate = writeNumericKeys(tl.rotate, asArray, single(v4 ? "value" : "angle", 0), v4);
			for (const ch of [
				"translate",
				"scale",
				"shear"
			]) if (tl[ch].length) o[ch] = writeNumericKeys(tl[ch], (v) => v, xy(ch === "scale" ? 1 : 0), v4);
			for (const ch of [
				"translateX",
				"translateY",
				"scaleX",
				"scaleY",
				"shearX",
				"shearY"
			]) {
				if (!tl[ch].length) continue;
				if (!v4) {
					warnings.push(`'${anim.name}': ${ch} keys need format 4.x and were skipped`);
					continue;
				}
				o[ch.toLowerCase()] = writeNumericKeys(tl[ch], asArray, single("value", ch.startsWith("scale") ? 1 : 0), v4);
			}
			if (tl.inherit.length) {
				if (v4) o.inherit = tl.inherit.map((k) => ({
					...k.time ? { time: round(k.time) } : {},
					inherit: k.value
				}));
				else warnings.push(`'${anim.name}': inherit keys need format 4.2 and were skipped`);
			}
			const extra = anim.extra.bones?.[boneName(tl.bone)];
			if (extra) Object.assign(o, clone(extra));
			if (Object.keys(o).length) (out.bones ??= {})[boneName(tl.bone)] = o;
		}
		for (const tl of anim.slots) {
			const o = {};
			if (tl.attachment.length) o.attachment = tl.attachment.map((k) => ({
				...v4 && !k.time ? {} : { time: round(k.time) },
				...k.value === null && v4 ? {} : { name: k.value }
			}));
			if (tl.color.length) o[v4 ? "rgba" : "color"] = writeNumericKeys(tl.color, (v) => v, (v) => ({ color: colorToHex(v, 4) }), v4);
			if (tl.rgba2.length) o[v4 ? "rgba2" : "twoColor"] = writeNumericKeys(tl.rgba2, (v) => v, (v) => ({
				light: colorToHex(v.slice(0, 4), 4),
				dark: colorToHex(v.slice(4, 7), 3)
			}), v4);
			if (v4) {
				if (tl.rgb.length) o.rgb = writeNumericKeys(tl.rgb, (v) => v, (v) => ({ color: colorToHex(v, 3) }), v4);
				if (tl.alpha.length) o.alpha = writeNumericKeys(tl.alpha, asArray, single("value", 1), v4);
				if (tl.rgb2.length) o.rgb2 = writeNumericKeys(tl.rgb2, (v) => v, (v) => ({
					light: colorToHex(v.slice(0, 3), 3),
					dark: colorToHex(v.slice(3, 6), 3)
				}), v4);
			} else if (tl.rgb.length || tl.alpha.length || tl.rgb2.length) warnings.push(`'${anim.name}': separate rgb/alpha keys need format 4.x and were skipped`);
			const extra = anim.extra.slots?.[slotName(tl.slot)];
			if (extra) Object.assign(o, clone(extra));
			if (Object.keys(o).length) (out.slots ??= {})[slotName(tl.slot)] = o;
		}
		if (anim.ik.length) {
			out.ik = {};
			for (const t of anim.ik) out.ik[sk.ik[t.constraint].name] = t.keys.map((k) => {
				const { curve, ...v } = k.value;
				const o = {};
				if (!v4 || k.time) o.time = round(k.time);
				if (v.mix !== 1) o.mix = v.mix;
				if (v.softness) o.softness = v.softness;
				if (!v4 || !v.bendPositive) o.bendPositive = v.bendPositive;
				if (v.compress) o.compress = true;
				if (v.stretch) o.stretch = true;
				if (curve !== void 0) o.curve = clone(curve);
				return o;
			});
		}
		for (const key of [
			"transform",
			"path",
			"physics"
		]) if (anim.extra[key]) out[key] = clone(anim.extra[key]);
		if (anim.deform.length) {
			const root = {};
			for (const t of anim.deform) {
				const keys = writeNumericKeys(t.keys, () => [0], (v) => {
					const o = {};
					if (v.offset) o.offset = v.offset;
					if (v.vertices.length) o.vertices = v.vertices.map(round);
					return o;
				}, v4, () => [1]);
				const skin = t.skin ?? "default";
				const slotKey = slotName(t.slot);
				if (v4) (((root[skin] ??= {})[slotKey] ??= {})[t.attachment] ??= {}).deform = keys;
				else ((root[skin] ??= {})[slotKey] ??= {})[t.attachment] = keys;
			}
			if (v4) out.attachments = root;
			else out.deform = root;
		}
		if (anim.extra.attachments && v4) for (const [skin, slots] of Object.entries(anim.extra.attachments)) for (const [slotKey, atts] of Object.entries(slots)) for (const [attName, timelines] of Object.entries(atts)) Object.assign((((out.attachments ??= {})[skin] ??= {})[slotKey] ??= {})[attName] ??= {}, clone(timelines));
		if (anim.drawOrder.length) out[v4 ? "drawOrder" : "draworder"] = anim.drawOrder.map((k) => {
			const o = {};
			if (!v4 || k.time) o.time = round(k.time);
			if (k.value) o.offsets = k.value.map((e) => ({
				slot: slotName(e.slot),
				offset: e.offset
			}));
			return o;
		});
		if (anim.events.length) out.events = anim.events.map((e) => {
			const { time, ...rest } = clone(e);
			return v4 && !time ? rest : {
				time: round(time),
				...rest
			};
		});
		for (const [k, v] of Object.entries(anim.extra)) if (![
			"bones",
			"slots",
			"attachments",
			"transform",
			"path",
			"physics"
		].includes(k)) out[k] = clone(v);
		return out;
	}
	//#endregion
	//#region src/core/atlas.js
	/**
	* @typedef {{ name: string, index: number, x: number, y: number, width: number, height: number,
	*   rotate: number, offsetX: number, offsetY: number, originalWidth: number, originalHeight: number,
	*   split: number[]|null, pad: number[]|null, extra: Record<string, string> }} AtlasRegion
	* @typedef {{ name: string, width: number, height: number, format: string, filter: string[],
	*   repeat: string, pma: boolean, scale: number|null, regions: AtlasRegion[], extra: Record<string, string> }} AtlasPage
	*/
	const ints = (v) => v.split(",").map((s) => Number(s.trim()));
	/** Parses atlas text. Returns { pages }. */
	function parseAtlas(text) {
		const lines = text.replace(/^﻿/, "").split(/\r?\n/);
		const pages = [];
		let page = null;
		let region = null;
		for (const raw of lines) {
			const line = raw.trim();
			if (!line) {
				page = null;
				region = null;
				continue;
			}
			const colon = line.indexOf(":");
			if (colon < 0) {
				if (!page) {
					page = {
						name: line,
						width: 0,
						height: 0,
						format: "RGBA8888",
						filter: ["Nearest", "Nearest"],
						repeat: "none",
						pma: false,
						scale: null,
						regions: [],
						extra: {}
					};
					pages.push(page);
				} else {
					region = {
						name: line,
						index: -1,
						x: 0,
						y: 0,
						width: 0,
						height: 0,
						rotate: 0,
						offsetX: 0,
						offsetY: 0,
						originalWidth: -1,
						originalHeight: -1,
						split: null,
						pad: null,
						extra: {}
					};
					page.regions.push(region);
				}
				continue;
			}
			if (!page) continue;
			const key = line.slice(0, colon).trim();
			const value = line.slice(colon + 1).trim();
			if (region) readRegionField(region, key, value);
			else readPageField(page, key, value);
		}
		for (const p of pages) for (const r of p.regions) {
			if (r.originalWidth < 0) r.originalWidth = r.width;
			if (r.originalHeight < 0) r.originalHeight = r.height;
		}
		return { pages };
	}
	function readPageField(page, key, value) {
		switch (key) {
			case "size":
				[page.width, page.height] = ints(value);
				break;
			case "format":
				page.format = value;
				break;
			case "filter":
				page.filter = value.split(",").map((s) => s.trim());
				break;
			case "repeat":
				page.repeat = value;
				break;
			case "pma":
				page.pma = value === "true";
				break;
			case "scale":
				page.scale = Number(value);
				break;
			default: page.extra[key] = value;
		}
	}
	function readRegionField(r, key, value) {
		switch (key) {
			case "bounds":
				[r.x, r.y, r.width, r.height] = ints(value);
				break;
			case "offsets":
				[r.offsetX, r.offsetY, r.originalWidth, r.originalHeight] = ints(value);
				break;
			case "xy":
				[r.x, r.y] = ints(value);
				break;
			case "size":
				[r.width, r.height] = ints(value);
				break;
			case "orig":
				[r.originalWidth, r.originalHeight] = ints(value);
				break;
			case "offset":
				[r.offsetX, r.offsetY] = ints(value);
				break;
			case "rotate":
				r.rotate = value === "true" ? 90 : value === "false" ? 0 : Number(value) || 0;
				break;
			case "index":
				r.index = Number(value);
				break;
			case "split":
				r.split = ints(value);
				break;
			case "pad":
				r.pad = ints(value);
				break;
			default: r.extra[key] = value;
		}
	}
	/**
	* Where a region's pixels are: `src` is the rectangle occupied in the page image (rotated
	* footprint) and `dst` where the unrotated packed image goes inside a canvas of the original
	* size (y down, whitespace restored).
	*/
	function regionPlacement(r) {
		const swap = Math.abs(r.rotate % 180) === 90;
		return {
			src: {
				x: r.x,
				y: r.y,
				width: swap ? r.height : r.width,
				height: swap ? r.width : r.height
			},
			dst: {
				x: r.offsetX,
				y: r.originalHeight - r.height - r.offsetY,
				width: r.width,
				height: r.height
			},
			rotate: r.rotate,
			originalWidth: r.originalWidth,
			originalHeight: r.originalHeight
		};
	}
	/** Writes pages in the current atlas format. */
	function writeAtlas(pages) {
		const out = [];
		for (const p of pages) {
			if (out.length) out.push("");
			out.push(p.name, `size: ${p.width}, ${p.height}`);
			if (p.format && p.format !== "RGBA8888") out.push(`format: ${p.format}`);
			out.push(`filter: ${(p.filter ?? ["Linear", "Linear"]).join(", ")}`);
			if (p.repeat && p.repeat !== "none") out.push(`repeat: ${p.repeat}`);
			if (p.pma) out.push("pma: true");
			if (p.scale) out.push(`scale: ${p.scale}`);
			for (const [k, v] of Object.entries(p.extra ?? {})) out.push(`${k}: ${v}`);
			for (const r of p.regions) {
				out.push(r.name, `bounds: ${r.x}, ${r.y}, ${r.width}, ${r.height}`);
				const ow = r.originalWidth ?? r.width;
				const oh = r.originalHeight ?? r.height;
				if (r.offsetX || r.offsetY || ow !== r.width || oh !== r.height) out.push(`offsets: ${r.offsetX ?? 0}, ${r.offsetY ?? 0}, ${ow}, ${oh}`);
				if (r.rotate) out.push(`rotate: ${r.rotate}`);
				if (r.index !== void 0 && r.index !== -1) out.push(`index: ${r.index}`);
				if (r.split) out.push(`split: ${r.split.join(", ")}`);
				if (r.pad) out.push(`pad: ${r.pad.join(", ")}`);
				for (const [k, v] of Object.entries(r.extra ?? {})) out.push(`${k}: ${v}`);
			}
		}
		return out.join("\n") + "\n";
	}
	//#endregion
	//#region src/core/binary.js
	const INHERIT = [
		"normal",
		"onlyTranslation",
		"noRotationOrReflection",
		"noScale",
		"noScaleOrReflection"
	];
	const BLEND$1 = [
		"normal",
		"additive",
		"multiply",
		"screen"
	];
	/** Bone timeline type ids, timeline names and value counts. */
	const BONE_TIMELINES = [
		["rotate", 1],
		["translate", 2],
		["translatex", 1],
		["translatey", 1],
		["scale", 2],
		["scalex", 1],
		["scaley", 1],
		["shear", 2],
		["shearx", 1],
		["sheary", 1]
	];
	const CONSTRAINT_IK = 0;
	const CONSTRAINT_PATH = 1;
	const CONSTRAINT_TRANSFORM = 2;
	const CONSTRAINT_PHYSICS = 3;
	const CONSTRAINT_SLIDER = 4;
	/** Slider constraint flags (mix flags as for IK constraints). */
	const SLIDER_SKIN = 1;
	const SLIDER_LOOP = 2;
	const SLIDER_ADDITIVE = 4;
	const SLIDER_TIME = 8;
	const SLIDER_MIX_NOT_0 = 16;
	const SLIDER_MIX_NOT_1 = 32;
	const SLIDER_BONE = 64;
	const SLIDER_LOCAL = 128;
	/** Physics constraint flags: which bone properties are simulated, the velocity limit and mass. */
	const PHYSICS_PROPERTIES = [
		[2, "x"],
		[4, "y"],
		[8, "rotate"],
		[16, "scaleX"],
		[32, "shearX"]
	];
	const PHYSICS_LIMIT = 64;
	const PHYSICS_MASS = 128;
	/** Physics values that skeleton-wide physics keys can drive, in flag-bit order. */
	const PHYSICS_GLOBALS = [
		"inertia",
		"strength",
		"damping",
		"mass",
		"wind",
		"gravity",
		"mix"
	];
	const PHYSICS_DEFAULTS = {
		inertia: .5,
		strength: 100,
		damping: .85,
		fps: 60,
		limit: 5e3
	};
	/** Physics key types by code (only wind keys have been observed so far). */
	const PHYSICS_KEY_TYPES = { 5: "wind" };
	const IK_SKIN = 1;
	const IK_BEND_NEGATIVE = 4;
	const IK_MIX_NOT_0 = 32;
	const IK_MIX_NOT_1 = 64;
	/** IK key flags: the previous segment is a bezier (8 floats follow) or stepped. */
	const IK_KEY_BEZIER = 128;
	const IK_KEY_STEPPED = 64;
	const POSITION_MODES = ["fixed", "percent"];
	const SPACING_MODES = [
		"length",
		"fixed",
		"percent",
		"proportional"
	];
	const ROTATE_MODES = [
		"tangent",
		"chain",
		"chainScale"
	];
	const TRANSFORM_PROPERTIES = [
		"rotate",
		"x",
		"y",
		"scaleX",
		"scaleY",
		"shearY"
	];
	const TRANSFORM_OFFSETS = [
		"rotation",
		"x",
		"y",
		"scaleX",
		"scaleY",
		"shearY"
	];
	/** Mix key, the property it applies to, and the mix it defaults to (index) when omitted. */
	const TRANSFORM_MIXES = [
		["mixRotate", "rotate"],
		["mixX", "x"],
		[
			"mixY",
			"y",
			1
		],
		["mixScaleX", "scaleX"],
		[
			"mixScaleY",
			"scaleY",
			3
		],
		["mixShearY", "shearY"]
	];
	const SLOT_ATTACHMENT = 0;
	const SLOT_RGBA = 1;
	const SLOT_RGBA2 = 3;
	const ATTACHMENT_REGION = 0;
	const ATTACHMENT_BOUNDINGBOX = 1;
	const ATTACHMENT_MESH = 2;
	const ATTACHMENT_LINKED_MESH = 3;
	/** Linked meshes: inherit the source mesh's deform keys. */
	const LINKED_TIMELINES = 128;
	const ATTACHMENT_PATH = 4;
	const ATTACHMENT_CLIPPING = 6;
	/** Path attachments: constant speed, weighted vertices. */
	const PATH_CLOSED = 16;
	const PATH_CONSTANT_SPEED = 32;
	const PATH_WEIGHTED = 64;
	/** Bounding box and clipping attachments: the vertices are weighted. */
	const VERTICES_WEIGHTED = 16;
	/** Colors exporters leave out of JSON when unchanged. */
	const DEFAULT_COLORS = {
		boundingbox: "60f000ff",
		path: "ff7f00ff"
	};
	/** Region/mesh: the attachment has a name different from its key. */
	const FLAG_NAME = 8;
	const FLAG_PATH = 16;
	const FLAG_COLOR = 32;
	/** Regions and meshes: an image sequence follows the path and color. */
	const FLAG_SEQUENCE = 64;
	/** Regions: rotation is present. Meshes: vertices are weighted. */
	const FLAG_ROTATION = 128;
	const FLAG_WEIGHTED = 128;
	const CURVE_LINEAR = 0;
	const CURVE_STEPPED = 1;
	const CURVE_BEZIER = 2;
	const DEFAULT_BONE_COLOR = "9b9b9bff";
	/** Animation sections between transform and deform keys: path, physics and slider keys. */
	const ANIMATION_SECTION_PATH = 0;
	const ANIMATION_SECTION_PHYSICS = 1;
	/** Slider key types by code (only mix keys have been observed so far), with their default value. */
	const SLIDER_KEY_TYPES = { 1: ["mix", 1] };
	/** Path constraint key types by code (only position keys have been observed so far). */
	const PATH_KEY_TYPES = { 0: "position" };
	const UNKNOWN_ANIMATION_SECTIONS = 3;
	const ATTACHMENT_DEFORM = 0;
	const ATTACHMENT_SEQUENCE = 1;
	/** Sequence key modes, by code. */
	const SEQUENCE_MODES = [
		"hold",
		"once",
		"loop",
		void 0,
		"onceReverse"
	];
	const TRANSFORM_KEY_MIXES = TRANSFORM_MIXES.map(([key]) => key);
	var Unsupported = class extends Error {
		constructor(what) {
			super(`${what} is not supported in .skel files yet; use skeleton JSON for this skeleton`);
			this.name = "Unsupported";
		}
	};
	var Reader = class {
		constructor(bytes) {
			this.b = bytes;
			this.p = 0;
			this.v = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
			this.strings = [];
			this.dec = new TextDecoder();
			this.slots = [];
		}
		slotName(i) {
			const s = this.slots[i];
			if (!s) throw new Error("invalid slot index in .skel data");
			return s.name;
		}
		check(n) {
			if (this.p + n > this.b.length) throw new Error("unexpected end of .skel data");
		}
		byte() {
			this.check(1);
			return this.b[this.p++];
		}
		bool() {
			return this.byte() !== 0;
		}
		float() {
			this.check(4);
			const v = this.v.getFloat32(this.p);
			this.p += 4;
			return shortestFloat(v);
		}
		uint() {
			this.check(4);
			const v = this.v.getUint32(this.p);
			this.p += 4;
			return v;
		}
		varint(positive = true) {
			let result = 0;
			let shift = 0;
			let b;
			do {
				b = this.byte();
				result |= (b & 127) << shift;
				shift += 7;
			} while (b & 128 && shift < 35);
			return positive ? result >>> 0 : result >>> 1 ^ -(result & 1);
		}
		string() {
			const n = this.varint();
			if (n === 0) return null;
			if (n === 1) return "";
			this.check(n - 1);
			const s = this.dec.decode(this.b.subarray(this.p, this.p + n - 1));
			this.p += n - 1;
			return s;
		}
		ref() {
			const i = this.varint();
			if (i === 0) return null;
			if (i > this.strings.length) throw new Error("invalid string reference in .skel data");
			return this.strings[i - 1];
		}
		color() {
			return this.uint().toString(16).padStart(8, "0");
		}
		color3() {
			this.check(3);
			const hex = [...this.b.subarray(this.p, this.p + 3)].map((x) => x.toString(16).padStart(2, "0")).join("");
			this.p += 3;
			return hex;
		}
	};
	/** The shortest decimal that encodes back to the same 32-bit float. */
	function shortestFloat(v) {
		if (!Number.isFinite(v) || v === 0) return v === 0 ? 0 : v;
		for (let digits = 6; digits <= 9; digits++) {
			const d = +v.toPrecision(digits);
			if (Math.fround(d) === v) return d;
		}
		return v;
	}
	const isSkel = (bytes) => bytes.length > 9 && bytes[8] > 1 && bytes[8] < 64;
	/** True when `bytes` look like a binary skeleton (hash, then a version string). */
	function isSkeletonBinary(bytes) {
		if (!isSkel(bytes)) return false;
		const len = bytes[8] - 1;
		const text = new TextDecoder().decode(bytes.subarray(9, 9 + len));
		return /^\d+\.\d+/.test(text);
	}
	function toBase64(bytes) {
		let s = "";
		for (const b of bytes) s += String.fromCharCode(b);
		return btoa(s).replace(/=+$/, "");
	}
	/**
	* Converts a binary skeleton into the skeleton JSON object structure (4.3 field names). Fields
	* that only exist in the binary encoding are kept under `_`-prefixed keys so they survive edits.
	*/
	function readSkeletonBinary(bytes) {
		const r = new Reader(bytes);
		const hash = toBase64(bytes.subarray(0, 8));
		r.p = 8;
		const version = r.string();
		if (!/^4\.3/.test(version ?? "")) throw new Unsupported(`Binary format ${version}`);
		const skeleton = {
			hash,
			[VERSION_FIELD]: version,
			x: r.float(),
			y: r.float(),
			width: r.float(),
			height: r.float()
		};
		const referenceScale = r.float();
		if (referenceScale !== 100) skeleton.referenceScale = referenceScale;
		const nonessential = r.bool();
		if (nonessential) {
			const fps = r.float();
			if (fps !== 30) skeleton.fps = fps;
			skeleton.images = r.string();
			skeleton.audio = r.string();
		}
		const out = {
			skeleton,
			_strings: []
		};
		const nStrings = r.varint();
		for (let i = 0; i < nStrings; i++) r.strings.push(r.string());
		out._strings = r.strings.slice();
		out.bones = [];
		const nBones = r.varint();
		for (let i = 0; i < nBones; i++) {
			const b = { name: r.string() };
			if (i > 0) b.parent = out.bones[r.varint()].name;
			const rotation = r.float();
			const x = r.float();
			const y = r.float();
			const scaleX = r.float();
			const scaleY = r.float();
			const shearX = r.float();
			const shearY = r.float();
			const inherit = INHERIT[r.byte()] ?? "normal";
			const length = r.float();
			if (length) b.length = length;
			if (rotation) b.rotation = rotation;
			if (x) b.x = x;
			if (y) b.y = y;
			if (scaleX !== 1) b.scaleX = scaleX;
			if (scaleY !== 1) b.scaleY = scaleY;
			if (shearX) b.shearX = shearX;
			if (shearY) b.shearY = shearY;
			if (inherit !== "normal") b.inherit = inherit;
			if (r.bool()) b.skin = true;
			if (nonessential) {
				const color = r.color();
				if (color !== DEFAULT_BONE_COLOR) b.color = color;
				const icon = r.string();
				if (icon !== null) b.icon = icon;
				const iconA = r.float();
				const iconB = r.float();
				const visible = r.bool();
				if (iconA !== 1) b._iconA = iconA;
				if (iconB !== 0) b._iconB = iconB;
				if (!visible) b._visible = false;
			}
			out.bones.push(b);
		}
		out.slots = [];
		const nSlots = r.varint();
		for (let i = 0; i < nSlots; i++) {
			const s = {
				name: r.string(),
				bone: out.bones[r.varint()].name
			};
			const color = r.color();
			const dark = r.color();
			if (color !== "ffffffff") s.color = color;
			if (dark !== "ffffffff") s.dark = dark.slice(2);
			const attachment = r.ref();
			if (attachment !== null) s.attachment = attachment;
			const blend = BLEND$1[r.byte()] ?? "normal";
			if (blend !== "normal") s.blend = blend;
			if (nonessential && !r.bool()) s._visible = false;
			out.slots.push(s);
			r.slots.push(s);
		}
		out.constraints = [];
		const nConstraints = r.varint();
		for (let i = 0; i < nConstraints; i++) {
			const name = r.string();
			const type = r.byte();
			if (type === CONSTRAINT_PHYSICS) {
				out.constraints.push(readPhysics(r, name, out));
				continue;
			}
			if (type === CONSTRAINT_SLIDER) {
				out.constraints.push(readSlider(r, name, out));
				continue;
			}
			const bones = [];
			const n = r.varint();
			for (let k = 0; k < n; k++) bones.push(out.bones[r.varint()].name);
			if (type === CONSTRAINT_IK) out.constraints.push(readIk(r, name, bones, out));
			else if (type === CONSTRAINT_PATH) out.constraints.push(readPath(r, name, bones, out));
			else if (type === CONSTRAINT_TRANSFORM) out.constraints.push(readTransform(r, name, bones, out));
			else throw new Unsupported(`Constraint type ${type} ('${name}')`);
		}
		if (!out.constraints.length) delete out.constraints;
		out.skins = [{
			name: "default",
			attachments: readSkin(r, out, nonessential)
		}];
		const nSkins = r.varint();
		for (let i = 0; i < nSkins; i++) {
			const skin = { name: r.string() };
			if (nonessential) {
				const color = r.color();
				if (color !== "ffffffff") skin._color = color;
			}
			const nBones = r.varint();
			if (nBones) skin.bones = [];
			for (let k = 0; k < nBones; k++) skin.bones.push(out.bones[r.varint()].name);
			const nConstraintRefs = r.varint();
			for (let k = 0; k < nConstraintRefs; k++) {
				const c = out.constraints?.[r.varint()];
				if (!c) throw new Error("invalid constraint index in .skel data");
				(skin[c.type] ??= []).push(c.name);
			}
			skin.attachments = readSkin(r, out, nonessential);
			out.skins.push(skin);
		}
		for (const skin of out.skins) for (const [slot, atts] of Object.entries(skin.attachments)) for (const a of Object.values(atts)) {
			if (a.type !== "linkedmesh") continue;
			if (a._skinIndex !== void 0) {
				a.skin = out.skins[a._skinIndex]?.name;
				delete a._skinIndex;
			}
			if (out.slots[a._sourceSlot]?.name === slot) delete a._sourceSlot;
		}
		out.events = {};
		const eventNames = [];
		const nEvents = r.varint();
		for (let i = 0; i < nEvents; i++) {
			const name = r.string();
			const e = {};
			const int = r.varint(false);
			const float = r.float();
			const string = r.string();
			const audio = r.string();
			if (int) e.int = int;
			if (float) e.float = float;
			if (string) e.string = string;
			if (audio !== null) {
				e.audio = audio;
				e.volume = r.float();
				e.balance = r.float();
			}
			out.events[name] = e;
			eventNames.push(name);
		}
		if (!eventNames.length) delete out.events;
		out.animations = {};
		const nAnimations = r.varint();
		for (let i = 0; i < nAnimations; i++) {
			const name = r.string();
			out.animations[name] = readAnimation(r, out, eventNames);
		}
		const animationNames = Object.keys(out.animations);
		for (const c of out.constraints ?? []) {
			if (c.type !== "slider") continue;
			c.animation = animationNames[r.varint()];
			if (c.animation === void 0) throw new Error("invalid animation index in .skel data");
		}
		if (r.p !== bytes.length) throw new Error(`unexpected data after the animations (${bytes.length - r.p} bytes)`);
		return out;
	}
	function readIk(r, name, bones, out) {
		const target = out.bones[r.varint()].name;
		const flags = r.byte();
		if (flags & -102) throw new Unsupported(`IK constraint options (flags 0x${flags.toString(16)}) on '${name}'`);
		const c = {
			type: "ik",
			name,
			target,
			bones
		};
		if (flags & IK_SKIN) c.skin = true;
		if (flags & IK_BEND_NEGATIVE && bones.length > 1) c.bendPositive = false;
		const mix = readMix(r, flags & IK_MIX_NOT_0, flags & IK_MIX_NOT_1);
		if (mix !== 1) c.mix = mix;
		return c;
	}
	/** A mix stored as two flags, "not 0" and "not 1"; a float follows only when both are set. */
	function readMix(r, not0, not1) {
		if (!not0) return 0;
		if (!not1) return 1;
		return r.float();
	}
	function readPath(r, name, bones, out) {
		const slot = out.slots[r.varint()].name;
		const flags = r.byte();
		if (flags & -64) throw new Unsupported(`Path constraint options (flags 0x${flags.toString(16)}) on '${name}'`);
		const c = {
			type: "path",
			name,
			slot,
			bones
		};
		if (flags & 1) c.skin = true;
		const positionMode = POSITION_MODES[flags >> 1 & 1];
		const spacingMode = SPACING_MODES[flags >> 2 & 3];
		const rotateMode = ROTATE_MODES[flags >> 4 & 3];
		if (positionMode !== "percent") c.positionMode = positionMode;
		if (spacingMode !== "length") c.spacingMode = spacingMode;
		if (rotateMode !== "tangent") c.rotateMode = rotateMode;
		const position = r.float();
		const spacing = r.float();
		if (position) c.position = position;
		if (spacing) c.spacing = spacing;
		const mixRotate = r.float();
		const mixX = r.float();
		const mixY = r.float();
		if (mixRotate !== 1) c.mixRotate = mixRotate;
		if (mixX !== 1) c.mixX = mixX;
		if (mixY !== mixX) c.mixY = mixY;
		return c;
	}
	/** Slider keys: per constraint, per type, curve keys. */
	function readSliderKeys(r, out, anim) {
		const n = r.varint();
		for (let i = 0; i < n; i++) {
			const name = out.constraints[r.varint()]?.name;
			if (name === void 0) throw new Error("invalid constraint index in .skel data");
			const nTypes = r.varint();
			for (let t = 0; t < nTypes; t++) {
				const code = r.byte();
				const type = SLIDER_KEY_TYPES[code];
				if (!type) throw new Unsupported(`Slider key type ${code}`);
				const [kind, def] = type;
				const frames = r.varint();
				r.varint();
				((anim.slider ??= {})[name] ??= {})[kind] = readCurveKeys(r, frames, (rr, key) => {
					const v = rr.float();
					if (v !== def) key.value = v;
					return 1;
				});
			}
		}
	}
	/** Path constraint keys: per constraint, per type, curve keys. */
	function readPathKeys(r, out, anim) {
		const n = r.varint();
		for (let i = 0; i < n; i++) {
			const name = out.constraints[r.varint()]?.name;
			if (name === void 0) throw new Error("invalid constraint index in .skel data");
			const nTypes = r.varint();
			for (let t = 0; t < nTypes; t++) {
				const code = r.byte();
				const kind = PATH_KEY_TYPES[code];
				if (!kind) throw new Unsupported(`Path constraint key type ${code}`);
				const frames = r.varint();
				r.varint();
				((anim.path ??= {})[name] ??= {})[kind] = readCurveKeys(r, frames, (rr, key) => {
					const v = rr.float();
					if (v !== 0) key.value = v;
					return 1;
				});
			}
		}
	}
	/** Physics keys: per constraint (index + 1; 0 = every constraint), per type, curve keys. */
	function readPhysicsKeys(r, out, anim) {
		const n = r.varint();
		for (let i = 0; i < n; i++) {
			const index = r.varint();
			const name = index === 0 ? "" : out.constraints[index - 1]?.name;
			if (name === void 0) throw new Error("invalid constraint index in .skel data");
			const nTypes = r.varint();
			for (let t = 0; t < nTypes; t++) {
				const code = r.byte();
				const kind = PHYSICS_KEY_TYPES[code];
				if (!kind) throw new Unsupported(`Physics key type ${code}`);
				const frames = r.varint();
				r.varint();
				((anim.physics ??= {})[name] ??= {})[kind] = readCurveKeys(r, frames, (rr, key) => {
					const v = rr.float();
					if (v !== 0) key.value = v;
					return 1;
				});
			}
		}
	}
	/** Slider constraint: flags, time and mix, then the driving bone and property. */
	function readSlider(r, name, out) {
		const c = {
			type: "slider",
			name
		};
		const flags = r.byte();
		if (flags & 37 || !(flags & SLIDER_MIX_NOT_0)) throw new Unsupported(`Slider constraint options (flags 0x${flags.toString(16)}) on '${name}'`);
		if (flags & SLIDER_SKIN) c.skin = true;
		if (flags & SLIDER_LOOP) c.loop = true;
		if (flags & SLIDER_ADDITIVE) c.additive = true;
		c.animation = null;
		if (flags & SLIDER_TIME) c.time = r.float();
		if (!(flags & SLIDER_MIX_NOT_0)) c.mix = 0;
		else if (flags & SLIDER_MIX_NOT_1) c.mix = r.float();
		if (flags & SLIDER_BONE) {
			c.bone = out.bones[r.varint()].name;
			const property = TRANSFORM_PROPERTIES[r.byte()];
			if (!property) throw new Unsupported(`Slider property on '${name}'`);
			c.property = property;
			if (r.float() !== 0 || r.float() !== 0) throw new Unsupported(`Slider property offsets on '${name}'`);
			c.scale = r.float();
			if (flags & SLIDER_LOCAL) c.local = true;
		}
		return c;
	}
	/** Physics constraint: bone, flags, simulated properties, then the simulation settings. */
	function readPhysics(r, name, out) {
		const c = {
			type: "physics",
			name,
			bone: out.bones[r.varint()].name
		};
		const flags = r.byte();
		if (flags & 1) c.skin = true;
		for (const [bit, key] of PHYSICS_PROPERTIES) if (flags & bit) c[key] = r.float();
		if (flags & PHYSICS_LIMIT) c.limit = r.float();
		const fps = r.byte();
		if (fps !== PHYSICS_DEFAULTS.fps) c.fps = fps;
		for (const key of [
			"inertia",
			"strength",
			"damping"
		]) {
			const v = r.float();
			if (v !== PHYSICS_DEFAULTS[key]) c[key] = v;
		}
		if (flags & PHYSICS_MASS) c.mass = shortestFloat(Math.fround(1 / r.float()));
		const wind = r.float();
		const gravity = r.float();
		if (wind) c.wind = wind;
		if (gravity) c.gravity = gravity;
		const globals = r.byte();
		if (globals & 128) throw new Unsupported(`Physics constraint options (0x${globals.toString(16)}) on '${name}'`);
		PHYSICS_GLOBALS.forEach((key, i) => {
			if (globals & 1 << i) c[`${key}Global`] = true;
		});
		return c;
	}
	function readTransform(r, name, bones, out) {
		const mappedByName = r.transformMapped ??= /* @__PURE__ */ new Map();
		const source = out.bones[r.varint()].name;
		const flags = r.byte();
		if (flags & 30) throw new Unsupported(`Transform constraint options (flags 0x${flags.toString(16)}) on '${name}'`);
		const c = {
			type: "transform",
			name,
			source,
			bones
		};
		if (flags & 1) c.skin = true;
		const properties = {};
		const mapped = /* @__PURE__ */ new Set();
		for (let p = flags >> 5; p > 0; p--) {
			const from = TRANSFORM_PROPERTIES[r.byte()];
			if (!from) throw new Unsupported(`Transform property on '${name}'`);
			const entry = {};
			const offset = r.float();
			if (offset) entry.offset = offset;
			entry.to = {};
			const nTo = r.varint();
			for (let t = 0; t < nTo; t++) {
				const to = TRANSFORM_PROPERTIES[r.byte()];
				if (!to) throw new Unsupported(`Transform property on '${name}'`);
				const target = {};
				const toOffset = r.float();
				const max = r.float();
				const scale = r.float();
				if (toOffset) target.offset = toOffset;
				if (max !== 1) target.max = max;
				if (scale !== 1) target.scale = scale;
				entry.to[to] = target;
				mapped.add(to);
			}
			properties[from] = entry;
		}
		const offsets = r.byte();
		if (offsets & -64) throw new Unsupported(`Transform offsets on '${name}'`);
		TRANSFORM_OFFSETS.forEach((key, bit) => {
			if (offsets & 1 << bit) c[key] = r.float();
		});
		c.properties = properties;
		mappedByName.set(name, mapped);
		const mixes = r.byte();
		if (mixes & -64) throw new Unsupported(`Transform mixes on '${name}'`);
		const value = TRANSFORM_MIXES.map((_, bit) => mixes & 1 << bit ? r.float() : 0);
		TRANSFORM_MIXES.forEach(([key, property, sameAs], bit) => {
			if (!mapped.has(property)) return;
			const def = sameAs === void 0 ? 1 : value[sameAs];
			if (value[bit] !== def) c[key] = value[bit];
		});
		return c;
	}
	/** Reads a vertex count and vertices (weighted: size hint, then bone count + bone/x/y/weight). */
	function readVertices(r, a, weighted) {
		const count = r.varint();
		a.vertexCount = count;
		a.vertices = [];
		if (weighted) {
			r.varint();
			for (let v = 0; v < count; v++) {
				const n = r.varint();
				a.vertices.push(n);
				for (let k = 0; k < n; k++) a.vertices.push(r.varint(), r.float(), r.float(), r.float());
			}
		} else for (let k = 0; k < count * 2; k++) a.vertices.push(r.float());
	}
	function setColor(a, color) {
		if (color !== DEFAULT_COLORS[a.type]) a.color = color;
	}
	function readSkin(r, out, nonessential) {
		const skin = {};
		const nSlots = r.varint();
		for (let i = 0; i < nSlots; i++) {
			const slot = out.slots[r.varint()].name;
			const atts = skin[slot] = {};
			const n = r.varint();
			for (let k = 0; k < n; k++) {
				const key = r.ref();
				atts[key] = readAttachment(r, r.byte(), key, nonessential);
			}
		}
		return skin;
	}
	function readAttachment(r, flags, key, nonessential) {
		const type = flags & 7;
		if (type === ATTACHMENT_BOUNDINGBOX || type === ATTACHMENT_CLIPPING) {
			if ((flags & -17) !== type) throw new Unsupported(`Attachment options (flags 0x${flags.toString(16)}) on '${key}'`);
			const a = { type: type === ATTACHMENT_CLIPPING ? "clipping" : "boundingbox" };
			if (type === ATTACHMENT_CLIPPING) a.end = r.slotName(r.varint());
			readVertices(r, a, !!(flags & VERTICES_WEIGHTED));
			if (nonessential) setColor(a, r.color());
			return a;
		}
		if (type === ATTACHMENT_PATH) {
			if (flags & -117) throw new Unsupported(`Path attachment options (flags 0x${flags.toString(16)}) on '${key}'`);
			const a = { type: "path" };
			if (flags & PATH_CLOSED) a.closed = true;
			if (!(flags & PATH_CONSTANT_SPEED)) a.constantSpeed = false;
			readVertices(r, a, !!(flags & PATH_WEIGHTED));
			a.lengths = [];
			for (let k = 0; k < a.vertexCount / 3; k++) a.lengths.push(r.float());
			if (nonessential) setColor(a, r.color());
			return a;
		}
		if (type === ATTACHMENT_LINKED_MESH) {
			if (flags & -144) throw new Unsupported(`Linked mesh options (flags 0x${flags.toString(16)}) on '${key}'`);
			const a = { type: "linkedmesh" };
			if (flags & FLAG_NAME) a.name = r.ref();
			a._sourceSlot = r.varint();
			const skin = r.varint();
			a.source = r.ref();
			if (skin) a._skinIndex = skin;
			if (!(flags & LINKED_TIMELINES)) a.timelines = false;
			if (nonessential) {
				a.width = r.float();
				a.height = r.float();
			}
			return a;
		}
		if (flags & -256) throw new Unsupported(`Attachment options (flags 0x${flags.toString(16)}) on '${key}'`);
		const a = {};
		if (flags & FLAG_NAME) a.name = r.ref();
		if (type === ATTACHMENT_REGION) {
			if (flags & FLAG_PATH) a.path = r.ref();
			if (flags & FLAG_COLOR) a.color = r.color();
			if (flags & FLAG_SEQUENCE) a.sequence = readSequence(r);
			a.rotation = flags & FLAG_ROTATION ? r.float() : 0;
			a.x = r.float();
			a.y = r.float();
			a.scaleX = r.float();
			a.scaleY = r.float();
			a.width = r.float();
			a.height = r.float();
			for (const [k, def] of [
				["rotation", 0],
				["x", 0],
				["y", 0],
				["scaleX", 1],
				["scaleY", 1]
			]) if (a[k] === def) delete a[k];
			return a;
		}
		if (type !== ATTACHMENT_MESH) throw new Unsupported(`Attachment type ${type} ('${key}')`);
		a.type = "mesh";
		if (flags & FLAG_PATH) a.path = r.ref();
		if (flags & FLAG_COLOR) a.color = r.color();
		if (flags & FLAG_SEQUENCE) a.sequence = readSequence(r);
		a.hull = r.varint();
		const count = r.varint();
		a.vertices = [];
		if (flags & FLAG_WEIGHTED) {
			r.varint();
			for (let v = 0; v < count; v++) {
				const n = r.varint();
				a.vertices.push(n);
				for (let k = 0; k < n; k++) a.vertices.push(r.varint(), r.float(), r.float(), r.float());
			}
		} else for (let k = 0; k < count * 2; k++) a.vertices.push(r.float());
		a.uvs = [];
		for (let k = 0; k < count * 2; k++) a.uvs.push(r.float());
		a.triangles = [];
		for (let k = 0; k < 3 * (2 * count - a.hull - 2); k++) a.triangles.push(r.varint());
		if (r.byte() !== 0) throw new Unsupported(`Mesh options ('${key}')`);
		if (nonessential) {
			const ne = r.varint();
			a.edges = [];
			for (let k = 0; k < ne; k++) a.edges.push(r.varint());
			a.width = r.float();
			a.height = r.float();
		}
		return a;
	}
	/** Sequence keys: time, (frame index << 4 | mode) as a 32-bit integer, delay. JSON leaves out a delay equal to the previous key's. */
	function readSequenceKeys(r, frames) {
		const keys = [];
		let lastDelay = 0;
		for (let f = 0; f < frames; f++) {
			const key = {};
			const time = r.float();
			const modeAndIndex = r.uint();
			const delay = r.float();
			const mode = SEQUENCE_MODES[modeAndIndex & 15];
			if (!mode) throw new Unsupported(`Sequence mode ${modeAndIndex & 15}`);
			if (time) key.time = time;
			if (mode !== "hold") key.mode = mode;
			if (modeAndIndex >> 4) key.index = modeAndIndex >> 4;
			if (delay !== lastDelay) key.delay = delay;
			lastDelay = delay;
			keys.push(key);
		}
		return keys;
	}
	/** Image sequence: frame count, number of the first image, digits, setup frame. */
	function readSequence(r) {
		const seq = { count: r.varint() };
		const start = r.varint();
		const digits = r.varint();
		const setup = r.varint();
		if (start !== 1) seq.start = start;
		if (digits !== 0) seq.digits = digits;
		if (setup !== 0) seq.setup = setup;
		return seq;
	}
	/** Reads keys of `n` values; the curve of a segment follows the segment's second key. */
	function readCurveKeys(r, frames, read) {
		const keys = [];
		for (let f = 0; f < frames; f++) {
			const key = { time: r.float() };
			const n = read(r, key);
			if (f > 0) {
				const type = r.byte();
				const prev = keys[f - 1];
				if (type === CURVE_STEPPED) prev.curve = "stepped";
				else if (type === CURVE_BEZIER) {
					prev.curve = [];
					for (let i = 0; i < 4 * n; i++) prev.curve.push(r.float());
				} else if (type !== CURVE_LINEAR) throw new Error(`invalid curve type ${type}`);
			}
			keys.push(key);
		}
		for (const k of keys) if (k.time === 0) delete k.time;
		return keys;
	}
	/** Deform keys: time, the previous segment's curve, then a value count, start offset and values. */
	function readDeformKeys(r, frames) {
		const keys = [];
		for (let f = 0; f < frames; f++) {
			const key = {};
			const time = r.float();
			if (time) key.time = time;
			if (f > 0) {
				const type = r.byte();
				const prev = keys[f - 1];
				if (type === CURVE_STEPPED) prev.curve = "stepped";
				else if (type === CURVE_BEZIER) prev.curve = [
					r.float(),
					r.float(),
					r.float(),
					r.float()
				];
				else if (type !== CURVE_LINEAR) throw new Error(`invalid curve type ${type}`);
			}
			const count = r.varint();
			if (count) {
				const offset = r.varint();
				if (offset) key.offset = offset;
				key.vertices = [];
				for (let k = 0; k < count; k++) key.vertices.push(r.float());
			}
			keys.push(key);
		}
		return keys;
	}
	function readAnimation(r, out, eventNames) {
		const anim = {};
		r.varint();
		const nSlots = r.varint();
		for (let i = 0; i < nSlots; i++) {
			const slot = out.slots[r.varint()].name;
			const timelines = (anim.slots ??= {})[slot] = {};
			const n = r.varint();
			for (let t = 0; t < n; t++) {
				const type = r.byte();
				const frames = r.varint();
				if (type === SLOT_ATTACHMENT) {
					timelines.attachment = [];
					for (let f = 0; f < frames; f++) {
						const time = r.float();
						const name = r.ref();
						const key = {};
						if (time) key.time = time;
						if (name !== null) key.name = name;
						timelines.attachment.push(key);
					}
				} else if (type === SLOT_RGBA) {
					r.varint();
					timelines.rgba = readCurveKeys(r, frames, (rr, key) => {
						key.color = rr.color();
						return 4;
					});
				} else if (type === SLOT_RGBA2) {
					r.varint();
					timelines.rgba2 = readCurveKeys(r, frames, (rr, key) => {
						key.light = rr.color();
						key.dark = rr.color3();
						return 7;
					});
				} else throw new Unsupported(`Slot timeline type ${type}`);
			}
		}
		const nBones = r.varint();
		for (let i = 0; i < nBones; i++) {
			const bone = out.bones[r.varint()].name;
			const timelines = (anim.bones ??= {})[bone] = {};
			const n = r.varint();
			for (let t = 0; t < n; t++) {
				const type = r.byte();
				const frames = r.varint();
				r.varint();
				const spec = BONE_TIMELINES[type];
				if (!spec) throw new Unsupported(`Bone timeline type ${type}`);
				const [kind, count] = spec;
				const def = kind.startsWith("scale") ? 1 : 0;
				timelines[kind] = readCurveKeys(r, frames, (rr, key) => {
					if (count === 1) {
						const v = rr.float();
						if (v !== def) key.value = v;
					} else {
						const x = rr.float();
						const y = rr.float();
						if (x !== def) key.x = x;
						if (y !== def) key.y = y;
					}
					return count;
				});
			}
		}
		const nIk = r.varint();
		for (let i = 0; i < nIk; i++) {
			const constraint = out.constraints[r.varint()].name;
			const frames = r.varint();
			r.varint();
			const keys = (anim.ik ??= {})[constraint] = [];
			for (let f = 0; f < frames; f++) {
				const flags = r.byte();
				const key = {};
				const time = r.float();
				if (time) key.time = time;
				if (!(flags & 1)) key.mix = 0;
				else if (flags & 2) key.mix = r.float();
				if (flags & 4) key.softness = r.float();
				if (!(flags & 8)) key.bendPositive = false;
				if (flags & 16) key.compress = true;
				if (flags & 32) key.stretch = true;
				if (flags & IK_KEY_STEPPED) {
					if (f > 0) keys[f - 1].curve = "stepped";
				} else if (flags & IK_KEY_BEZIER) {
					const curve = [];
					for (let k = 0; k < 8; k++) curve.push(r.float());
					if (f > 0) keys[f - 1].curve = curve;
				}
				keys.push(key);
			}
		}
		const nTransform = r.varint();
		for (let i = 0; i < nTransform; i++) {
			const constraint = out.constraints[r.varint()].name;
			const frames = r.varint();
			r.varint();
			const mapped = r.transformMapped?.get(constraint) ?? new Set(TRANSFORM_PROPERTIES);
			(anim.transform ??= {})[constraint] = readCurveKeys(r, frames, (rr, key) => {
				TRANSFORM_MIXES.forEach(([mix, property]) => {
					const v = rr.float();
					if (v !== 1 && mapped.has(property)) key[mix] = v;
				});
				return TRANSFORM_KEY_MIXES.length;
			});
		}
		for (let s = 0; s < UNKNOWN_ANIMATION_SECTIONS; s++) if (s === ANIMATION_SECTION_PATH) readPathKeys(r, out, anim);
		else if (s === ANIMATION_SECTION_PHYSICS) readPhysicsKeys(r, out, anim);
		else readSliderKeys(r, out, anim);
		const nSkins = r.varint();
		for (let i = 0; i < nSkins; i++) {
			const skin = out.skins[r.varint()]?.name;
			if (!skin) throw new Error("invalid skin index in .skel data");
			const nSlots = r.varint();
			for (let k = 0; k < nSlots; k++) {
				const slot = r.slotName(r.varint());
				const nAttachments = r.varint();
				for (let a = 0; a < nAttachments; a++) {
					const attachment = r.ref();
					const type = r.byte();
					const frames = r.varint();
					const timelines = (((anim.attachments ??= {})[skin] ??= {})[slot] ??= {})[attachment] ??= {};
					if (type === ATTACHMENT_DEFORM) {
						r.varint();
						timelines.deform = readDeformKeys(r, frames);
					} else if (type === ATTACHMENT_SEQUENCE) timelines.sequence = readSequenceKeys(r, frames);
					else throw new Unsupported(`Attachment timeline type ${type}`);
				}
			}
		}
		const nDraw = r.varint();
		for (let i = 0; i < nDraw; i++) {
			const key = {};
			const time = r.float();
			if (time) key.time = time;
			const n = r.varint();
			if (n) key.offsets = [];
			for (let k = 0; k < n; k++) key.offsets.push({
				slot: out.slots[r.varint()].name,
				offset: r.varint() | 0
			});
			(anim.drawOrder ??= []).push(key);
		}
		if (r.varint() !== 0) throw new Unsupported("An unknown animation section");
		const nEvents = r.varint();
		for (let i = 0; i < nEvents; i++) {
			const time = r.float();
			const key = {
				...time ? { time } : {},
				name: eventNames[r.varint()]
			};
			const int = r.varint(false);
			const float = r.float();
			const def = out.events[key.name] ?? {};
			if (int !== (def.int ?? 0)) key.int = int;
			if (float !== (def.float ?? 0)) key.float = float;
			if (r.bool()) key.string = r.string();
			if (def.audio) {
				key.volume = r.float();
				key.balance = r.float();
			}
			(anim.events ??= []).push(key);
		}
		const color = r.color();
		if (color !== "ffffffff") anim._color = color;
		return anim;
	}
	//#endregion
	//#region src/core/draw.js
	const QUAD = [
		0,
		1,
		2,
		0,
		2,
		3
	];
	const identity = (u, v, out) => (out[0] = u, out[1] = v, out);
	/**
	* The texture entry of an atlas region: { tex, trim, map(u, v, out) }. `trim` is the packed part of
	* the image in image UVs; `map` turns image UVs into page UVs (trimming and rotation included).
	*/
	function regionEntry(tex, r, pageWidth, pageHeight) {
		const p = regionPlacement(r);
		const ow = Math.max(1, p.originalWidth);
		const oh = Math.max(1, p.originalHeight);
		const { x: dx, y: dy, width: w, height: h } = p.dst;
		const rad = -p.rotate * Math.PI / 180;
		const cos = Math.round(Math.cos(rad) * 1e6) / 1e6;
		const sin = Math.round(Math.sin(rad) * 1e6) / 1e6;
		const cx = p.src.width / 2;
		const cy = p.src.height / 2;
		return {
			tex,
			trim: [
				dx / ow,
				dy / oh,
				(dx + w) / ow,
				(dy + h) / oh
			],
			map(u, v, out) {
				const qx = Math.min(w, Math.max(0, u * ow - dx)) - w / 2;
				const qy = Math.min(h, Math.max(0, v * oh - dy)) - h / 2;
				out[0] = (p.src.x + cx + qx * cos - qy * sin) / pageWidth;
				out[1] = (p.src.y + cy + qx * sin + qy * cos) / pageHeight;
				return out;
			}
		};
	}
	/**
	* An image-name lookup for an atlas. `textureOf(page)` gives each page's texture (any object the
	* renderer understands; null skips the page) and may report its size as { width, height }.
	*/
	function atlasLookup(atlas, textureOf) {
		const regions = /* @__PURE__ */ new Map();
		for (const page of atlas.pages) {
			const tex = textureOf(page);
			if (!tex) continue;
			const pw = page.width || tex.width || 1;
			const ph = page.height || tex.height || 1;
			for (const r of page.regions) regions.set(r.index >= 0 ? `${r.name}${r.index}` : r.name, regionEntry(tex, r, pw, ph));
		}
		return (name) => regions.get(name) ?? null;
	}
	/** A lookup for loose images (no atlas): `textures` maps image names to textures. */
	function imageLookup(textures) {
		const entries = /* @__PURE__ */ new Map();
		for (const [name, tex] of textures instanceof Map ? textures : Object.entries(textures)) entries.set(name, {
			tex,
			trim: [
				0,
				0,
				1,
				1
			],
			map: identity
		});
		return (name) => entries.get(name) ?? null;
	}
	/**
	* Walks every visible region and mesh of a posed skeleton in draw order, masked by clipping
	* attachments, and calls `emit(tex, blend, positions, uvs, triangles, light, dark)` for each.
	* `tint` multiplies every color; `skip(slot, attachment)` leaves attachments out; `between(slot)` is
	* called as each slot's turn comes, before its attachment (a scene draws its actors there).
	*/
	function drawSkeletonGeometry(sk, pose, lookup, emit, { tint = [
		1,
		1,
		1,
		1
	], skip = null, between = null } = {}) {
		let clipper = null;
		let clipEnd = null;
		const uv = [0, 0];
		for (const i of pose.drawOrder) {
			const slot = sk.slots[i];
			between?.(i);
			const att = slot ? pose.slotAttachment(sk, i) : null;
			const type = att ? att.type ?? "region" : null;
			if (att && type === "clipping" && !skip?.(i, att)) {
				clipper = new Clipper(pose.worldVertices(sk, i, att));
				clipEnd = att.end === i ? null : att.end ?? null;
			} else if (att && (type === "region" || type === "mesh" || type === "linkedmesh") && !skip?.(i, att)) attachmentGeometry(sk, pose, i, att, type, lookup, tint, clipper, uv, emit);
			if (clipper && clipEnd === i) clipper = null;
		}
	}
	function attachmentGeometry(sk, pose, i, att, type, lookup, tint, clipper, uv, emit) {
		const source = type === "region" ? att : sk.meshSource(i, att);
		if (!source) return;
		const entry = lookup(pose.imageOf(i, type === "mesh" ? source : att));
		if (!entry) return;
		const c = pose.color[i];
		const ac = att.color ?? [
			1,
			1,
			1,
			1
		];
		const light = [
			c[0] * ac[0] * tint[0],
			c[1] * ac[1] * tint[1],
			c[2] * ac[2] * tint[2],
			c[3] * ac[3] * tint[3]
		];
		const dark = pose.dark[i];
		const blend = sk.slots[i].blend ?? "normal";
		let positions;
		let uvs;
		let triangles;
		if (type === "region") {
			const m = pose.attachmentWorld(sk, i, att);
			const [u0, v0, u1, v1] = entry.trim;
			const hw = att.width / 2;
			const hh = att.height / 2;
			positions = [];
			uvs = [];
			for (const [u, v] of [
				[u0, v0],
				[u1, v0],
				[u1, v1],
				[u0, v1]
			]) {
				const lx = -hw + u * att.width;
				const ly = hh - v * att.height;
				positions.push(m.a * lx + m.c * ly + m.tx, m.b * lx + m.d * ly + m.ty);
				entry.map(u, v, uv);
				uvs.push(uv[0], uv[1]);
			}
			triangles = QUAD;
		} else {
			positions = pose.worldVertices(sk, i, att);
			const n = positions.length / 2;
			uvs = new Array(n * 2);
			for (let k = 0; k < n; k++) {
				entry.map(source.uvs[2 * k], source.uvs[2 * k + 1], uv);
				uvs[2 * k] = uv[0];
				uvs[2 * k + 1] = uv[1];
			}
			triangles = source.triangles;
		}
		if (clipper) clipper.clip(positions, uvs, triangles, (p, t, tri) => emit(entry.tex, blend, p, t, tri, light, dark));
		else emit(entry.tex, blend, positions, uvs, triangles, light, dark);
	}
	//#endregion
	//#region src/webgl/renderer.js
	const FLOATS = 12;
	const MAX_VERTICES = 65535;
	const VERTEX_SHADER = `
attribute vec2 a_position;
attribute vec2 a_uv;
attribute vec4 a_light;
attribute vec4 a_dark;
uniform mat3 u_projection;
varying vec2 v_uv;
varying vec4 v_light;
varying vec4 v_dark;
void main() {
  v_uv = a_uv;
  v_light = a_light;
  v_dark = a_dark;
  gl_Position = vec4((u_projection * vec3(a_position, 1.0)).xy, 0.0, 1.0);
}`;
	const FRAGMENT_SHADER = `
precision mediump float;
uniform sampler2D u_texture;
uniform float u_pma;
varying vec2 v_uv;
varying vec4 v_light;
varying vec4 v_dark;
void main() {
  vec4 t = texture2D(u_texture, v_uv);
  vec3 c = u_pma > 0.5 ? (t.a > 0.0 ? t.rgb / t.a : vec3(0.0)) : t.rgb;
  float a = t.a * v_light.a;
  vec3 rgb = c * v_light.rgb + (1.0 - c) * v_dark.rgb * v_dark.a;
  gl_FragColor = vec4(rgb * a, a);
}`;
	/** Blend functions for premultiplied output, by slot blend mode. */
	const BLEND = {
		normal: ["ONE", "ONE_MINUS_SRC_ALPHA"],
		additive: ["ONE", "ONE"],
		multiply: ["DST_COLOR", "ONE_MINUS_SRC_ALPHA"],
		screen: ["ONE", "ONE_MINUS_SRC_COLOR"]
	};
	function compile(gl, type, source) {
		const shader = gl.createShader(type);
		gl.shaderSource(shader, source);
		gl.compileShader(shader);
		if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(`shader: ${gl.getShaderInfoLog(shader)}`);
		return shader;
	}
	var WebGLRenderer = class {
		/** @param {WebGLRenderingContext | WebGL2RenderingContext} gl */
		constructor(gl) {
			this.gl = gl;
			const program = gl.createProgram();
			gl.attachShader(program, compile(gl, gl.VERTEX_SHADER, VERTEX_SHADER));
			gl.attachShader(program, compile(gl, gl.FRAGMENT_SHADER, FRAGMENT_SHADER));
			gl.linkProgram(program);
			if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(`program: ${gl.getProgramInfoLog(program)}`);
			this.program = program;
			this.attributes = [
				"a_position",
				"a_uv",
				"a_light",
				"a_dark"
			].map((n) => gl.getAttribLocation(program, n));
			this.uniforms = {
				projection: gl.getUniformLocation(program, "u_projection"),
				texture: gl.getUniformLocation(program, "u_texture"),
				pma: gl.getUniformLocation(program, "u_pma")
			};
			this.vertices = new Float32Array(MAX_VERTICES * FLOATS);
			this.indices = new Uint16Array(MAX_VERTICES * 3);
			this.vertexBuffer = gl.createBuffer();
			this.indexBuffer = gl.createBuffer();
			this.vertexCount = 0;
			this.indexCount = 0;
			this.texture = null;
			this.blend = null;
			this.drawCalls = 0;
			this.drawing = false;
		}
		/** Uploads an image (img, canvas, ImageBitmap…) as a texture. */
		createTexture(image, { pma = false, linear = true, mipmaps = false } = {}) {
			const gl = this.gl;
			const texture = gl.createTexture();
			gl.bindTexture(gl.TEXTURE_2D, texture);
			const flip = gl.getParameter(gl.UNPACK_FLIP_Y_WEBGL);
			const premultiply = gl.getParameter(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL);
			gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
			gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
			gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
			gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, flip);
			gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, premultiply);
			const filter = linear ? gl.LINEAR : gl.NEAREST;
			gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter);
			const pow2 = (n) => (n & n - 1) === 0;
			const canMip = mipmaps && (gl instanceof (globalThis.WebGL2RenderingContext ?? Object) || pow2(image.width) && pow2(image.height));
			if (canMip) gl.generateMipmap(gl.TEXTURE_2D);
			gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, canMip ? gl.LINEAR_MIPMAP_LINEAR : filter);
			gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
			gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
			return {
				texture,
				width: image.width,
				height: image.height,
				pma
			};
		}
		/**
		* Texture lookup for an atlas: `pageImages` maps page file names to images. Returns a function
		* from image name to a texture entry (or null).
		*/
		atlasTextures(atlas, pageImages) {
			return atlasLookup(atlas, (page) => {
				const image = pageImages instanceof Map ? pageImages.get(page.name) : pageImages[page.name];
				return image ? this.createTexture(image, {
					pma: page.pma,
					linear: !page.filter?.[0]?.startsWith("Nearest")
				}) : null;
			});
		}
		/** Texture lookup for loose images: `images` maps image names to images (no trimming). */
		imageTextures(images, options = {}) {
			const textures = /* @__PURE__ */ new Map();
			for (const [name, image] of images instanceof Map ? images : Object.entries(images)) textures.set(name, this.createTexture(image, options));
			return imageLookup(textures);
		}
		/**
		* Starts a frame for a `width` x `height` drawing buffer. The camera centers world point
		* (x, y) with `zoom` pixels per unit; world Y points up.
		*/
		begin(width, height, camera = {
			x: 0,
			y: 0,
			zoom: 1
		}) {
			const sx = 2 * camera.zoom / width;
			const sy = 2 * camera.zoom / height;
			this.beginMatrix([
				sx,
				0,
				0,
				0,
				sy,
				0,
				-camera.x * sx,
				-camera.y * sy,
				1
			]);
		}
		/**
		* Starts a frame with any projection: `matrix` is a column-major 3x3 matrix from world
		* coordinates to clip space (engine integrations such as the Phaser plugin use it).
		*/
		beginMatrix(matrix) {
			const gl = this.gl;
			gl.useProgram(this.program);
			gl.uniformMatrix3fv(this.uniforms.projection, false, new Float32Array(matrix));
			gl.uniform1i(this.uniforms.texture, 0);
			gl.enable(gl.BLEND);
			gl.disable(gl.DEPTH_TEST);
			gl.disable(gl.CULL_FACE);
			this.texture = null;
			this.blend = null;
			this.drawCalls = 0;
			this.drawing = true;
		}
		end() {
			this.flush();
			this.drawing = false;
		}
		/**
		* Draws every visible region and mesh of a posed skeleton in draw order, masked by clipping
		* attachments. `skip(slot, attachment)` can leave attachments out. `between(slot)` is called
		* as each slot's turn comes, before its attachment, to draw something else there (a scene draws
		* its actors at their slots this way).
		*/
		drawSkeleton(sk, pose, lookup, options = {}) {
			drawSkeletonGeometry(sk, pose, lookup, (tex, blend, positions, uvs, triangles, light, dark) => {
				this.use(tex, blend);
				this.emit(positions, uvs, triangles, light, dark);
			}, options);
		}
		/** Appends a triangle mesh (flat positions and page UVs) to the batch. */
		emit(positions, uvs, triangles, light, dark) {
			const n = positions.length / 2;
			if (!this.reserve(n, triangles.length)) return;
			const base = this.vertexCount;
			for (let k = 0; k < n; k++) this.vertex(positions[2 * k], positions[2 * k + 1], uvs[2 * k], uvs[2 * k + 1], light, dark);
			for (let k = 0; k < triangles.length; k++) this.indices[this.indexCount++] = base + triangles[k];
		}
		/** Draws a solid line from (x0, y0) to (x1, y1) in world units, `width` units thick. */
		line(x0, y0, x1, y1, width, color) {
			const dx = x1 - x0;
			const dy = y1 - y0;
			const len = Math.hypot(dx, dy);
			if (len < 1e-9) return;
			const nx = -dy / len * (width / 2);
			const ny = dx / len * (width / 2);
			this.use(this.white(), "normal");
			if (!this.reserve(4, 6)) return;
			const base = this.vertexCount;
			this.vertex(x0 + nx, y0 + ny, .5, .5, color, null);
			this.vertex(x1 + nx, y1 + ny, .5, .5, color, null);
			this.vertex(x1 - nx, y1 - ny, .5, .5, color, null);
			this.vertex(x0 - nx, y0 - ny, .5, .5, color, null);
			this.index(base, base + 1, base + 2, base, base + 2, base + 3);
		}
		/** A 1x1 white texture for solid colors. */
		white() {
			if (!this.whiteTexture) {
				const gl = this.gl;
				const texture = gl.createTexture();
				gl.bindTexture(gl.TEXTURE_2D, texture);
				gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([
					255,
					255,
					255,
					255
				]));
				gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
				gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
				this.whiteTexture = {
					texture,
					width: 1,
					height: 1,
					pma: false
				};
			}
			return this.whiteTexture;
		}
		/** Frees a texture made by `createTexture`. */
		deleteTexture(tex) {
			if (this.texture === tex) this.flush();
			this.gl.deleteTexture(tex.texture);
		}
		use(tex, blend) {
			if (this.texture !== tex || this.blend !== blend) {
				this.flush();
				this.texture = tex;
				this.blend = blend;
			}
		}
		/** Makes room for a mesh, flushing if needed. Returns false if it can never fit. */
		reserve(vertices, indices) {
			if (vertices > MAX_VERTICES || indices > this.indices.length) return false;
			if (this.vertexCount + vertices > MAX_VERTICES || this.indexCount + indices > this.indices.length) this.flush();
			return true;
		}
		vertex(x, y, u, v, light, dark) {
			const o = this.vertexCount++ * FLOATS;
			const f = this.vertices;
			f[o] = x;
			f[o + 1] = y;
			f[o + 2] = u;
			f[o + 3] = v;
			f[o + 4] = light[0];
			f[o + 5] = light[1];
			f[o + 6] = light[2];
			f[o + 7] = light[3];
			f[o + 8] = dark ? dark[0] : 0;
			f[o + 9] = dark ? dark[1] : 0;
			f[o + 10] = dark ? dark[2] : 0;
			f[o + 11] = dark ? 1 : 0;
		}
		index(...list) {
			for (const i of list) this.indices[this.indexCount++] = i;
		}
		flush() {
			if (!this.indexCount || !this.texture) {
				this.vertexCount = 0;
				this.indexCount = 0;
				return;
			}
			const gl = this.gl;
			gl.activeTexture(gl.TEXTURE0);
			gl.bindTexture(gl.TEXTURE_2D, this.texture.texture);
			gl.uniform1f(this.uniforms.pma, this.texture.pma ? 1 : 0);
			const [src, dst] = BLEND[this.blend] ?? BLEND.normal;
			gl.blendFunc(gl[src], gl[dst]);
			gl.bindBuffer(gl.ARRAY_BUFFER, this.vertexBuffer);
			gl.bufferData(gl.ARRAY_BUFFER, this.vertices.subarray(0, this.vertexCount * FLOATS), gl.DYNAMIC_DRAW);
			gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.indexBuffer);
			gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, this.indices.subarray(0, this.indexCount), gl.DYNAMIC_DRAW);
			const stride = 48;
			const sizes = [
				2,
				2,
				4,
				4
			];
			let offset = 0;
			this.attributes.forEach((loc, k) => {
				if (loc >= 0) {
					gl.enableVertexAttribArray(loc);
					gl.vertexAttribPointer(loc, sizes[k], gl.FLOAT, false, stride, offset * 4);
				}
				offset += sizes[k];
			});
			gl.drawElements(gl.TRIANGLES, this.indexCount, gl.UNSIGNED_SHORT, 0);
			this.drawCalls++;
			this.vertexCount = 0;
			this.indexCount = 0;
		}
		dispose() {
			const gl = this.gl;
			gl.deleteBuffer(this.vertexBuffer);
			gl.deleteBuffer(this.indexBuffer);
			gl.deleteProgram(this.program);
			if (this.whiteTexture) gl.deleteTexture(this.whiteTexture.texture);
		}
	};
	//#endregion
	exports.ATTACHMENT_TYPES = ATTACHMENT_TYPES;
	exports.Affine = Affine;
	exports.Animation = Animation;
	exports.AnimationState = AnimationState;
	exports.BLEND_MODES = BLEND_MODES;
	exports.BONE_CHANNELS = BONE_CHANNELS;
	exports.CHANNELS = CHANNELS;
	exports.FORMAT = FORMAT;
	exports.INHERIT_MODES = INHERIT_MODES;
	exports.LoadError = LoadError;
	exports.Pose = Pose;
	exports.QUAD = QUAD;
	exports.SLOT_CHANNELS = SLOT_CHANNELS;
	exports.SPLIT_CHANNELS = SPLIT_CHANNELS;
	exports.ScenePlayer = ScenePlayer;
	exports.Skeleton = Skeleton;
	exports.TEXTURE_FILTERS = TEXTURE_FILTERS;
	exports.WebGLRenderer = WebGLRenderer;
	exports.actorSlots = actorSlots;
	exports.applyDrawOrder = applyDrawOrder;
	exports.atlasLookup = atlasLookup;
	exports.cloneTransform = cloneTransform;
	Object.defineProperty(exports, "curve", {
		enumerable: true,
		get: function() {
			return curve_exports;
		}
	});
	exports.defaultSettings = defaultSettings;
	exports.drawSkeletonGeometry = drawSkeletonGeometry;
	exports.emptyBoneTimeline = emptyBoneTimeline;
	exports.emptySlotTimeline = emptySlotTimeline;
	exports.findAttachment = findAttachment;
	exports.identityTransform = identityTransform;
	exports.imageLookup = imageLookup;
	exports.isSkeletonBinary = isSkeletonBinary;
	exports.isSkeletonJson = isSkeletonJson;
	exports.keyIndexAt = keyIndexAt;
	exports.lerp = lerp;
	exports.lerpTransform = lerpTransform;
	exports.loadScene = loadScene;
	exports.makeAttachment = makeAttachment;
	exports.makeBone = makeBone;
	exports.makeKey = makeKey;
	exports.makeSlot = makeSlot;
	exports.moveAttachment = moveAttachment;
	exports.parseAtlas = parseAtlas;
	exports.readSceneManifest = readSceneManifest;
	exports.readSettings = readSettings;
	exports.readSkeletonBinary = readSkeletonBinary;
	exports.readSkeletonJson = readSkeletonJson;
	exports.regionEntry = regionEntry;
	exports.regionPlacement = regionPlacement;
	exports.resort = resort;
	exports.sample = sample;
	exports.sampleComponent = sampleComponent;
	exports.sceneDrawList = sceneDrawList;
	exports.setKey = setKey;
	exports.toAffine = toAffine;
	exports.transform = transform;
	exports.uniqueName = uniqueName;
	exports.vertexCount = vertexCount;
	exports.wrapDegrees = wrapDegrees;
	exports.writeAtlas = writeAtlas;
	exports.writeSkeletonJson = writeSkeletonJson;
	return exports;
})({});
