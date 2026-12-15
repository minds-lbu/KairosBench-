package com.erp.inventory.infrastructure.persistence;

import jakarta.persistence.*;

/**
 * Number-range allocator for material and count documents.
 *
 * <p>One row per allocated number, using the identity column as the monotonic source.
 * Chosen over a native sequence read because it needs no vendor-specific SQL and no
 * schema management outside {@code ddl-auto}; the extra insert sits on a path that
 * already writes a document, its lines and its segments.
 */
@Entity
@Table(name = "document_numbers")
public class JpaDocumentNumber {

    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    Long id;

    public JpaDocumentNumber() {}
}
