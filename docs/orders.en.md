# Working with orders

[Русская версия](orders.md)

## Create an order

1. Add the shop under **Setup → Shops**.
2. To order a project item, select its row on **Projects** and click **Order part**. For a confirmed catalog match, PartsDB suggests the current shortage after accounting for other reservations. For an unmatched item, the form uses the full requirement. Saving below the suggested minimum displays a warning and leaves the order unsaved.
3. To record an order without a project item, open **Orders → Create Order**. Select the catalog section and fill in the part’s key fields.
4. In either form, select the shop, enter the order number and enter a positive whole quantity. Add a description if needed. Saving opens the record under **Current orders**.

A project item shows **Ordered** after you create an order from its row. Select the item to see the part details saved in the order in the **Properties** table.

To add another item to an existing order, right-click its row on **Projects**, choose **Link to existing order** and select the active order. Repeat for each item if the delivery serves multiple projects. The order quantity is allocated to linked items in the order they were linked. For items only linked to existing orders, **Ordered** appears when the pending quantity covers their requirement.

## View and track an order

To unlink a project item from an order, select it on **Projects** and click **Reset**. PartsDB clears its order and catalog links, shows **Not Found**, and keeps the orders and their other items.

- Select a record under **Current orders**. You can update its quantity, description and part properties. The order details also show its linked projects and items.
- Click **View order** to open the shop’s website. Configure the shop’s order-page URL and browser under **Setup → Shops**.
- To track a shipment, select an enabled tracking plugin in **Delivery service**, enter the **Tracking number** and click **Track delivery**. If the plugin requires browser settings, configure them in the plugin’s settings.

## Receive or cancel an order

Select the record under **Current orders** and click **Complete order**.

- **Delivered**. PartsDB adds the received quantity recorded on the order to the linked or matching catalog card. If there is no matching card, PartsDB creates one using the saved order properties. For a partial shipment, enter the quantity actually received before completing the order. Record the expected remainder as a separate active order if needed.
- **Revoked / deleted**. The order moves to history as cancelled. Its linked demand becomes eligible for purchasing again if a shortage remains.
- **Back**. The dialog closes and the order stays active.

Cancelled and delivered orders appear under **Order History**, where their details can be viewed and copied.

## What receipt changes in projects

PartsDB links the received catalog card to items whose requirements still match the order. The item stays **Ordered** if another active order covers the remaining shortage.

| Project status | Result |
| --- | --- |
| Not reserved | The item shows **Found**. |
| Reserved | The item’s requirement enters the stock reservation. It shows **Reserved** if enough stock is available or **Not enough** if a shortage remains. |
| Closed | The item shows **Found**. The project stays outside reservations and shortage calculations. |

For example, a reserved item requires 10 parts and there is no free stock. Receiving 6 adds them to inventory, the item’s reservation retains the full requirement of 10, and 4 remain to purchase. When another 4 arrive and stock covers the requirement after other reservations, the item shows **Reserved**.

[Reservation and purchase calculation rules](project-reservations.en.md)
