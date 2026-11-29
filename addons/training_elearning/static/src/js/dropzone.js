import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

// Practical deposit: files can be dropped on the zone; the native file input stays the source of truth.
export class LearningDropzone extends Interaction {
    static selector = "[data-learning-dropzone]";

    dynamicContent = {
        _root: {
            "t-on-dragover": this.onDragOver,
            "t-on-dragleave": this.onDragLeave,
            "t-on-drop": this.onDrop,
            "t-att-class": () => ({ o_dragging: this.dragging }),
        },
        "input[type=file]": { "t-on-change": this.showNames },
    };

    setup() {
        this.dragging = false;
        this.input = this.el.querySelector("input[type=file]");
        this.names = this.el.querySelector("[data-learning-dropzone-names]");
    }

    onDragOver(event) {
        event.preventDefault();
        this.dragging = true;
    }

    onDragLeave() {
        this.dragging = false;
    }

    onDrop(event) {
        event.preventDefault();
        this.dragging = false;
        if (event.dataTransfer?.files?.length) {
            this.input.files = event.dataTransfer.files;
            this.showNames();
        }
    }

    showNames() {
        this.names.textContent = [...this.input.files].map((file) => file.name).join(", ");
    }
}

registry.category("public.interactions").add("training_elearning.dropzone", LearningDropzone);
