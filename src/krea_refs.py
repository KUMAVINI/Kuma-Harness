"""Krea 2 with several reference pictures: a front and a side view, a person
and a thing to hold. The edit LoRA is needed; without it the picture falls apart."""

MOST = 4


def script(count):
    """The program for this many references. DGL lists are written out."""
    names = [f"reference_{i}_path" for i in range(count)]
    loads = "\n".join(
        f"    pixels_{i} = image::to_f32(image::load({name}), channels = 3)\n"
        f"    ref_{i} = vae_to_dit_latents(vae, vae_encode(vae, pixels_{i}, rng = encode_rng))"
        for i, name in enumerate(names)
    )
    refs = ", ".join(f"ref_{i}" for i in range(count))
    media = ", ".join(f"pixels_{i}" for i in range(count))
    fields = "\n".join(f'    {name} = ""' for name in names)
    return f"""# version: 0.0.0
# Krea 2 Turbo with the general edit LoRA, guided by several pictures at once.
var {{
    model_path = ""
    text_path = ""
    vision_path = ""
    vae_path = ""
    lora_path = ""
{fields}
    output_path = ""
    seed = 42
    steps = 8
    width = 1024
    height = 1024
}}

fn main(prompt) {{
    model = apply_lora(load_dit(model_path, family = "krea2", params_backend = "cpu"), load_lora(lora_path))
    text = load_text_encoder(text_path, family = "krea2", vision_path = vision_path, params_backend = "cpu")
    vae = load_vae(vae_path, family = "krea2", params_backend = "cpu")
    encode_rng = make_rng("cuda", seed = seed)
{loads}
    base = tensor::zeros(latent_shape(vae, width = width, height = height))
    positive = encode_prompt(text, prompt, width = width, height = height, media = [{media}])
    guided = predictor(model, positive, ref_latents = [{refs}], ref_index_mode = "increase", force_ref_timestep_zero = false)
    sigmas = make_sigmas(guided, latent = base, steps = steps, scheduler = "discrete")
    rng = make_rng("cuda", seed = seed)
    start = add_noise(guided, base, tensor::randn_like(base, rng = rng), sigma = sigmas[0])
    latent = sample(start, sigmas, predict = guided, method = "euler", rng = rng)
    image = vae_decode(vae, dit_to_vae_latents(vae, latent))
    return {{output_path = image::save(output_path, image)}}
}}
"""


def fit(image):
    """A reference near one megapixel, in steps the model can take."""
    from PySide6.QtCore import Qt

    scale = min(1, (1024 * 1024 / max(1, image.width() * image.height())) ** 0.5)
    w, h = (max(256, round(x * scale / 16) * 16) for x in (image.width(), image.height()))
    return image.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
