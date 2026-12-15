package com.erp.inventory.application;

import com.erp.inventory.domain.model.MaterialDocumentLine;
import com.erp.inventory.domain.model.MovementType;
import com.erp.inventory.domain.model.ReasonCode;
import com.erp.inventory.domain.model.SourceClass;

import java.util.List;

/**
 * The command to post a goods movement. The document number and posting time are
 * assigned by {@link PostGoodsMovement} from its ports, so a caller cannot forge
 * either.
 *
 * @param reason     required for movement types that record a deviation; may be null otherwise
 * @param decisionId links the posting to the AI decision that proposed it (Class C1 / D1); may be null
 */
public record GoodsMovement(MovementType movementType,
                            SourceClass sourceClass,
                            ReasonCode reason,
                            String createdBy,
                            String decisionId,
                            List<MaterialDocumentLine> lines) {

    public GoodsMovement {
        if (movementType == null) throw new IllegalArgumentException("movement type required");
        if (sourceClass == null) throw new IllegalArgumentException("source class required");
        if (lines == null || lines.isEmpty()) throw new IllegalArgumentException("at least one line required");
        lines = List.copyOf(lines);
    }
}
