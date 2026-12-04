from app.recipes.booking import BookingRecipe
from app.recipes.form_upload import FormUploadRecipe
from app.recipes.registry import RecipeContext, RecipeRegistry, RecipeResult, registry

registry.register("booking_transactional", BookingRecipe())
registry.register("form_fill_and_upload", FormUploadRecipe())

__all__ = ["BookingRecipe", "FormUploadRecipe", "RecipeContext", "RecipeRegistry", "RecipeResult", "registry"]
