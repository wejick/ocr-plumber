package ocr

import (
	"bytes"
	"encoding/json"
	"errors"
	"regexp"
)

type decimalValue struct {
	Text string
}

func (d *decimalValue) UnmarshalJSON(data []byte) error {
	data = bytes.TrimSpace(data)
	if bytes.Equal(data, []byte("null")) {
		d.Text = ""
		return nil
	}
	var value string
	if len(data) > 0 && data[0] == '"' {
		if err := json.Unmarshal(data, &value); err != nil {
			return err
		}
	} else {
		var number json.Number
		if err := json.Unmarshal(data, &number); err != nil {
			return err
		}
		value = number.String()
	}
	if !decimalPattern.MatchString(value) {
		return errors.New("invalid decimal value")
	}
	d.Text = value
	return nil
}

var decimalPattern = regexp.MustCompile(`^-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?$`)

type veryfiDocument struct {
	ID                  int64            `json:"id"`
	InvoiceNumber       *string          `json:"invoice_number"`
	PurchaseOrderNumber *string          `json:"purchase_order_number"`
	Date                *string          `json:"date"`
	DueDate             *string          `json:"due_date"`
	CurrencyCode        *string          `json:"currency_code"`
	Subtotal            *decimalValue    `json:"subtotal"`
	Tax                 *decimalValue    `json:"tax"`
	Tip                 *decimalValue    `json:"tip"`
	Discount            *decimalValue    `json:"discount"`
	Total               *decimalValue    `json:"total"`
	Vendor              *veryfiVendor    `json:"vendor"`
	LineItems           []veryfiLineItem `json:"line_items"`
}

type veryfiVendor struct {
	Name *string `json:"name"`
}

type veryfiLineItem struct {
	Description *string       `json:"description"`
	Quantity    *decimalValue `json:"quantity"`
	Price       *decimalValue `json:"price"`
	Total       *decimalValue `json:"total"`
	SKU         *string       `json:"sku"`
}

type veryfiAnyDocument struct {
	ID             int64            `json:"id"`
	DeliveryDate   *string          `json:"delivery_date"`
	RecipientName  *string          `json:"recipient_name"`
	SignatureName  *string          `json:"signature_name"`
	TrackingNumber *string          `json:"tracking_number"`
	DeliveryStatus *string          `json:"delivery_status"`
	LineItems      []veryfiLineItem `json:"line_items"`
}

func mapReceipt(document *veryfiDocument) ReceiptV1 {
	var merchant *string
	if document.Vendor != nil {
		merchant = document.Vendor.Name
	}
	return ReceiptV1{
		Merchant:  merchant,
		Date:      document.Date,
		Currency:  document.CurrencyCode,
		Subtotal:  decimalString(document.Subtotal),
		Tax:       decimalString(document.Tax),
		Tip:       decimalString(document.Tip),
		Discount:  decimalString(document.Discount),
		Total:     decimalString(document.Total),
		LineItems: mapLineItems(document.LineItems),
	}
}

func mapInvoice(document *veryfiDocument) InvoiceV1 {
	var vendor *string
	if document.Vendor != nil {
		vendor = document.Vendor.Name
	}
	return InvoiceV1{
		InvoiceNumber:       document.InvoiceNumber,
		PurchaseOrderNumber: document.PurchaseOrderNumber,
		Vendor:              vendor,
		Date:                document.Date,
		DueDate:             document.DueDate,
		Currency:            document.CurrencyCode,
		Subtotal:            decimalString(document.Subtotal),
		Tax:                 decimalString(document.Tax),
		Total:               decimalString(document.Total),
		LineItems:           mapLineItems(document.LineItems),
	}
}

func mapDeliveryProof(document *veryfiAnyDocument) DeliveryProofV1 {
	return DeliveryProofV1{
		DeliveryDate:   document.DeliveryDate,
		RecipientName:  document.RecipientName,
		SignatureName:  document.SignatureName,
		TrackingNumber: document.TrackingNumber,
		DeliveryStatus: document.DeliveryStatus,
		LineItems:      mapLineItems(document.LineItems),
	}
}

func mapLineItems(items []veryfiLineItem) []LineItem {
	mapped := make([]LineItem, len(items))
	for index, item := range items {
		mapped[index] = LineItem{
			Description: item.Description,
			Quantity:    decimalNumber(item.Quantity),
			UnitPrice:   decimalString(item.Price),
			Total:       decimalString(item.Total),
			SKU:         item.SKU,
		}
	}
	return mapped
}

func decimalString(value *decimalValue) *string {
	if value == nil || value.Text == "" {
		return nil
	}
	text := value.Text
	return &text
}

func decimalNumber(value *decimalValue) *json.Number {
	if value == nil || value.Text == "" {
		return nil
	}
	number := json.Number(value.Text)
	return &number
}
