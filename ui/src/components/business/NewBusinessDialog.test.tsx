import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const create = vi.fn();
const push = vi.fn();
const success = vi.fn();
const error = vi.fn();

vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("sonner", () => ({ toast: { success: (m: string) => success(m), error: (m: string) => error(m) } }));
vi.mock("@/context/BusinessContext", () => ({ useBusiness: () => ({ create }) }));

import { NewBusinessDialog } from "./NewBusinessDialog";

describe("new business dialog", () => {
    beforeEach(() => {
        create.mockReset();
        push.mockReset();
        success.mockReset();
        error.mockReset();
    });

    it("creates a gym by default and opens its dashboard", async () => {
        create.mockResolvedValue({ id: 5, name: "FitZone Gym", template_key: "gym" });
        const close = vi.fn();
        render(<NewBusinessDialog open onOpenChange={close} />);
        fireEvent.change(screen.getByLabelText("Business name"), { target: { value: "  FitZone Gym  " } });
        fireEvent.click(screen.getByRole("button", { name: "Create business" }));
        await waitFor(() => expect(create).toHaveBeenCalledWith("FitZone Gym", "gym"));
        expect(push).toHaveBeenCalledWith("/crm/gym");
        expect(close).toHaveBeenCalledWith(false);
    });

    it("can create a real-estate or a general business", async () => {
        create.mockResolvedValue({ id: 6, name: "Prime", template_key: "real_estate" });
        render(<NewBusinessDialog open onOpenChange={vi.fn()} />);
        fireEvent.change(screen.getByLabelText("Business name"), { target: { value: "Prime" } });
        fireEvent.click(screen.getByLabelText(/Real estate/));
        fireEvent.click(screen.getByRole("button", { name: "Create business" }));
        await waitFor(() => expect(create).toHaveBeenCalledWith("Prime", "real_estate"));
        expect(push).toHaveBeenCalledWith("/crm/estate");
    });

    it("refuses a name that is too short without calling the server", () => {
        render(<NewBusinessDialog open onOpenChange={vi.fn()} />);
        fireEvent.change(screen.getByLabelText("Business name"), { target: { value: "A" } });
        fireEvent.click(screen.getByRole("button", { name: "Create business" }));
        expect(create).not.toHaveBeenCalled();
        expect(error).toHaveBeenCalled();
    });

    it("keeps the form open and shows the server's reason when creating fails", async () => {
        create.mockRejectedValue(new Error("A business with this name already exists."));
        const close = vi.fn();
        render(<NewBusinessDialog open onOpenChange={close} />);
        fireEvent.change(screen.getByLabelText("Business name"), { target: { value: "Dup" } });
        fireEvent.click(screen.getByRole("button", { name: "Create business" }));
        await waitFor(() => expect(error).toHaveBeenCalledWith("A business with this name already exists."));
        expect(close).not.toHaveBeenCalled();
        expect(push).not.toHaveBeenCalled();
    });
});
