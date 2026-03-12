from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ImagenResult:
    image_path: Path
    model: str
    prompt: str
    aspect_ratio: str
    safety_filter_level: str
    person_generation: str


class VertexImagen:
    """Vertex AI Imagen image generator. Imports are lazy for dry-run support."""

    def generate_image_to_png(
        self,
        *,
        prompt: str,
        out_path: Path,
        gcp_project: str | None,
        vertex_location: str,
        model: str,
        aspect_ratio: str,
        safety_filter_level: str,
        person_generation: str,
    ) -> ImagenResult:
        import vertexai  # type: ignore
        from vertexai.preview.vision_models import ImageGenerationModel  # type: ignore

        # Uses ADC (GOOGLE_APPLICATION_CREDENTIALS) by default.
        vertexai.init(project=gcp_project, location=vertex_location)

        generation_model = ImageGenerationModel.from_pretrained(model)
        images = generation_model.generate_images(
            prompt=prompt,
            number_of_images=1,
            aspect_ratio=aspect_ratio,
            safety_filter_level=safety_filter_level,
            person_generation=person_generation,
        )
        if not images:
            raise RuntimeError(
                "Imagen returned no images (empty result). "
                "This may be due to safety filtering of the prompt or a transient API issue."
            )
        try:
            first_image = images[0]
        except (IndexError, KeyError, TypeError) as e:
            raise RuntimeError(
                "Imagen returned no images (empty result). "
                "This may be due to safety filtering of the prompt or a transient API issue."
            ) from e

        out_path.parent.mkdir(parents=True, exist_ok=True)
        # The SDK's Image object supports .save().
        first_image.save(location=str(out_path), include_generation_parameters=False)

        return ImagenResult(
            image_path=out_path,
            model=model,
            prompt=prompt,
            aspect_ratio=aspect_ratio,
            safety_filter_level=safety_filter_level,
            person_generation=person_generation,
        )

