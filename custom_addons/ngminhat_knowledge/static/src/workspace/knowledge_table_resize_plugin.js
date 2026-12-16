import { TableResizePlugin } from "@html_editor/main/table/table_resize_plugin";
import {
    closestElement,
    getAdjacentNextSiblings,
    getAdjacentPreviousSiblings,
} from "@html_editor/utils/dom_traversal";
import { getColumnIndex } from "@html_editor/utils/table";

const BORDER_GRAB_PX = 7;
const MIN_COL_WIDTH = 33;

function isCellElement(node) {
    return node && (node.nodeName === "TD" || node.nodeName === "TH");
}

export class KnowledgeTableResizePlugin extends TableResizePlugin {
    isHoveringTdBorder(ev) {
        const cell = closestElement(ev.target, "td, th");
        if (!cell || !cell.isContentEditable || !this.editable.contains(cell)) {
            return false;
        }
        const rect = cell.getBoundingClientRect();
        if (ev.clientX <= rect.left + BORDER_GRAB_PX) {
            return "left";
        }
        if (ev.clientX >= rect.right - BORDER_GRAB_PX) {
            return "right";
        }
        if (ev.clientY <= rect.top + BORDER_GRAB_PX) {
            return "top";
        }
        if (ev.clientY >= rect.bottom - BORDER_GRAB_PX) {
            return "bottom";
        }
        return false;
    }

    _syncFirstRowColumnWidths(table) {
        const firstRow = table.querySelector("tr");
        if (!firstRow) {
            return [];
        }
        const firstCells = [...firstRow.children].filter(isCellElement);
        const measured = firstCells.map((c) => Math.max(MIN_COL_WIDTH, c.getBoundingClientRect().width));
        firstCells.forEach((c, idx) => {
            c.style.width = `${Math.round(measured[idx] * 100) / 100}px`;
        });
        for (const row of table.querySelectorAll("tr")) {
            if (row === firstRow || closestElement(row, "table") !== table) {
                continue;
            }
            for (const cell of row.children) {
                if (isCellElement(cell) && cell.style.width) {
                    cell.style.removeProperty("width");
                }
            }
        }
        return firstCells;
    }

    resizeTable(ev, direction, target1, target2) {
        if (direction !== "col") {
            return super.resizeTable(ev, direction, target1, target2);
        }
        ev.preventDefault();
        const position = target1 ? (target2 ? "middle" : "last") : "first";
        const refCell = target1 || target2;
        const table = closestElement(refCell, "table");
        if (!table) {
            return;
        }

        const isRTL = this.config.direction === "rtl";
        const editableStyle = getComputedStyle(this.editable);
        const enclosingCell = closestElement(table.parentElement, "td, th");
        const containerWidth = enclosingCell
            ? enclosingCell.getBoundingClientRect().width
            : this.editable.clientWidth;
        const maxWidth = Math.max(
            MIN_COL_WIDTH,
            containerWidth -
                parseFloat(editableStyle.paddingLeft || "0") -
                parseFloat(editableStyle.paddingRight || "0")
        );

        const tableRect = table.getBoundingClientRect();
        const clampedTableWidth = Math.min(tableRect.width, maxWidth);
        table.style.width = `${Math.round(clampedTableWidth * 100) / 100}px`;

        const firstCells = this._syncFirstRowColumnWidths(table);
        if (!firstCells.length) {
            return;
        }
        const nthColumn = getColumnIndex(refCell);
        let item = firstCells[nthColumn];
        let neighbor = firstCells[nthColumn + 1];
        if (position === "first") {
            item = firstCells[0];
            neighbor = undefined;
        } else if (position === "last") {
            item = firstCells[firstCells.length - 1];
            neighbor = undefined;
        } else if (isRTL) {
            [item, neighbor] = [neighbor, item];
        }
        if (!item) {
            return;
        }

        if (position === "middle") {
            if (!neighbor) {
                return;
            }
            const itemRect = item.getBoundingClientRect();
            const neighborRect = neighbor.getBoundingClientRect();
            const currentSize = itemRect.width;
            const currentNeighborSize = neighborRect.width;
            const rawNewSize = isRTL
                ? itemRect.right - ev.clientX
                : ev.clientX - itemRect.left;
            const minDelta = MIN_COL_WIDTH - currentSize;
            const maxDelta = currentNeighborSize - MIN_COL_WIDTH;
            const sizeDelta = Math.max(minDelta, Math.min(maxDelta, rawNewSize - currentSize));
            const newSize = currentSize + sizeDelta;
            const newNeighborSize = currentNeighborSize - sizeDelta;
            if (newSize >= MIN_COL_WIDTH && newNeighborSize >= MIN_COL_WIDTH) {
                item.style.width = `${Math.round(newSize * 100) / 100}px`;
                neighbor.style.width = `${Math.round(newNeighborSize * 100) / 100}px`;
            }
            return;
        }

        if (position === "last") {
            const itemRect = item.getBoundingClientRect();
            let sizeDelta = isRTL
                ? itemRect.left - ev.clientX
                : ev.clientX - itemRect.right;
            const curTableWidth = table.getBoundingClientRect().width;
            const minDelta = MIN_COL_WIDTH - itemRect.width;
            const maxDelta = maxWidth - curTableWidth;
            sizeDelta = Math.max(minDelta, Math.min(maxDelta, sizeDelta));
            const nextItemWidth = itemRect.width + sizeDelta;
            const nextTableWidth = curTableWidth + sizeDelta;
            if (nextItemWidth >= MIN_COL_WIDTH && nextTableWidth <= maxWidth + 0.5) {
                table.style.width = `${Math.round(nextTableWidth * 100) / 100}px`;
                item.style.width = `${Math.round(nextItemWidth * 100) / 100}px`;
            }
            return;
        }

        return super.resizeTable(ev, direction, target1, target2);
    }

    onMousedown(ev) {
        if (ev.button !== 0) {
            return;
        }
        const side = this.isHoveringTdBorder(ev);
        if (!side) {
            return;
        }
        const cell = closestElement(ev.target, "td, th");
        if (!cell) {
            return;
        }
        ev.preventDefault();
        const isRTL = this.config.direction === "rtl";
        const direction = side === "top" || side === "bottom" ? "row" : "col";
        let target1;
        let target2;
        const row = closestElement(cell, "tr");
        if (side === "top" && row) {
            target1 = getAdjacentPreviousSiblings(row).find((n) => n.nodeName === "TR");
            target2 = row;
        } else if (side === "bottom" && row) {
            target1 = row;
            target2 = getAdjacentNextSiblings(row).find((n) => n.nodeName === "TR");
        } else if (side === "right") {
            if (isRTL) {
                target1 = getAdjacentPreviousSiblings(cell).find(isCellElement);
                target2 = cell;
            } else {
                target1 = cell;
                target2 = getAdjacentNextSiblings(cell).find(isCellElement);
            }
        } else if (side === "left") {
            if (isRTL) {
                target1 = cell;
                target2 = getAdjacentNextSiblings(cell).find(isCellElement);
            } else {
                target1 = getAdjacentPreviousSiblings(cell).find(isCellElement);
                target2 = cell;
            }
        }

        this.isResizingTable = true;
        this.setTableResizeCursor(direction);
        const onMove = (moveEv) => {
            if ((target1 && !target1.isConnected) || (target2 && !target2.isConnected)) {
                return onStop(moveEv);
            }
            this.resizeTable(moveEv, direction, target1, target2);
        };
        const onStop = (stopEv) => {
            stopEv.preventDefault();
            this.isResizingTable = false;
            this.setTableResizeCursor(false);
            this.dependencies.history.addStep();
            this.document.removeEventListener("mousemove", onMove);
            this.document.removeEventListener("mouseup", onStop);
            this.document.removeEventListener("mouseleave", onStop);
        };
        this.document.addEventListener("mousemove", onMove);
        this.document.addEventListener("mouseup", onStop);
        this.document.addEventListener("mouseleave", onStop);
    }
}
